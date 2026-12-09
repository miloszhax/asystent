"""Wykonawca narzędzi computer use (computer_toolset_20260801) dla Windows.

Claude wysyła bloki tool_use, których `name` to nazwa akcji (screenshot, left_click,
type, key, scroll, zoom, ...). Ta klasa wykonuje je za pomocą pyautogui i mss.

Współrzędne od Claude są w przestrzeni pikseli ZMNIEJSZONEGO zrzutu ekranu,
więc przeliczamy je z powrotem na prawdziwe piksele ekranu.
"""
from __future__ import annotations

import base64
import io
import sys
import time

from . import config

# Na Windows włączamy świadomość DPI, żeby mss i pyautogui widziały te same piksele
# (bez tego przy skalowaniu 125%/150% kliknięcia trafiałyby obok).
if sys.platform == "win32":
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

# Mapowanie nazw klawiszy (styl xdotool, którego używa Claude) na nazwy pyautogui
KEY_MAP = {
    "return": "enter", "enter": "enter", "kp_enter": "enter",
    "escape": "esc", "esc": "esc",
    "backspace": "backspace", "back_space": "backspace",
    "delete": "delete", "del": "delete",
    "tab": "tab", "space": "space",
    "ctrl": "ctrl", "control": "ctrl", "control_l": "ctrl", "control_r": "ctrlright",
    "alt": "alt", "alt_l": "alt", "alt_r": "altright",
    "shift": "shift", "shift_l": "shift", "shift_r": "shiftright",
    "super": "win", "super_l": "win", "super_r": "winright", "win": "win",
    "meta": "win", "cmd": "win",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "page_up": "pageup", "pageup": "pageup", "prior": "pageup",
    "page_down": "pagedown", "pagedown": "pagedown", "next": "pagedown",
    "home": "home", "end": "end", "insert": "insert",
    "caps_lock": "capslock", "print": "printscreen", "menu": "apps",
    "minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".",
    "slash": "/", "backslash": "\\", "semicolon": ";", "apostrophe": "'",
    "bracketleft": "[", "bracketright": "]", "grave": "`",
}
for _i in range(1, 25):
    KEY_MAP[f"f{_i}"] = f"f{_i}"


def map_key(name: str) -> str:
    k = name.strip()
    low = k.lower()
    if low in KEY_MAP:
        return KEY_MAP[low]
    if low.startswith("kp_") and low[3:].isdigit():
        return "num" + low[3:]
    return low if len(k) > 1 else k.lower()


def parse_combo(combo: str) -> list[str]:
    # "ctrl+shift+s" -> ["ctrl", "shift", "s"]; obsługuje też samo "+"
    if combo.strip() == "+":
        return ["+"]
    return [map_key(p) for p in combo.split("+") if p != ""]


class ActionError(Exception):
    pass


class Computer:
    """Wykonuje akcje członków computer toolset na lokalnym ekranie."""

    def __init__(self):
        import pyautogui  # import tutaj, żeby moduł dało się importować bez ekranu

        self.pg = pyautogui
        pyautogui.FAILSAFE = True  # mysz w lewy górny róg = awaryjne zatrzymanie
        pyautogui.PAUSE = 0.05
        self.screen_w, self.screen_h = pyautogui.size()
        self.scale = min(1.0, config.SCREEN_MAX_W / self.screen_w, config.SCREEN_MAX_H / self.screen_h)
        self.img_w = int(self.screen_w * self.scale)
        self.img_h = int(self.screen_h * self.scale)

    # --- przeliczanie współrzędnych ---
    def to_screen(self, xy) -> tuple[int, int]:
        if xy is None:
            raise ActionError("Brak współrzędnych")
        x, y = xy
        sx = round(x / self.scale)
        sy = round(y / self.scale)
        sx = max(0, min(self.screen_w - 1, sx))
        sy = max(0, min(self.screen_h - 1, sy))
        return sx, sy

    # --- obrazy ---
    def _grab(self, region=None):
        import mss
        from PIL import Image

        with mss.mss() as sct:
            mon = sct.monitors[1]  # monitor główny
            if region:
                left, top, right, bottom = region
                box = {"left": mon["left"] + left, "top": mon["top"] + top,
                       "width": max(1, right - left), "height": max(1, bottom - top)}
            else:
                box = mon
            raw = sct.grab(box)
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    @staticmethod
    def _encode(img) -> dict:
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png",
                       "data": base64.b64encode(buf.getvalue()).decode()},
        }

    def screenshot_block(self) -> dict:
        from PIL import Image

        img = self._grab()
        if self.scale < 1.0:
            img = img.resize((self.img_w, self.img_h), Image.LANCZOS)
        return self._encode(img)

    def zoom_block(self, region) -> dict:
        from PIL import Image

        x0, y0 = self.to_screen(region[:2])
        x1, y1 = self.to_screen(region[2:])
        img = self._grab((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
        # zachowujemy limity obrazu (maks. 1920x1080 na wszelki wypadek)
        s = min(1.0, config.SCREEN_MAX_W / img.width, config.SCREEN_MAX_H / img.height)
        if s < 1.0:
            img = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
        return self._encode(img)

    # --- modyfikatory ---
    def _with_modifiers(self, text, fn):
        mods = parse_combo(text) if text else []
        for m in mods:
            self.pg.keyDown(m)
        try:
            fn()
        finally:
            for m in reversed(mods):
                self.pg.keyUp(m)

    def _type_text(self, text: str):
        if text.isascii():
            self.pg.write(text, interval=0.01)
            return
        # Polskie znaki (ą, ę, ł...) - wklejamy przez schowek i przywracamy jego zawartość
        import pyperclip

        try:
            old = pyperclip.paste()
        except Exception:
            old = None
        pyperclip.copy(text)
        time.sleep(0.05)
        self.pg.hotkey("ctrl", "v")
        time.sleep(0.15)
        if old is not None:
            try:
                pyperclip.copy(old)
            except Exception:
                pass

    # --- główna funkcja ---
    def run(self, name: str, inp: dict):
        """Wykonuje akcję. Zwraca zawartość tool_result (str albo lista bloków)."""
        pg = self.pg
        if name == "screenshot":
            return [self.screenshot_block()]
        if name == "zoom":
            return [self.zoom_block(inp["region"])]
        if name in ("left_click", "right_click", "middle_click", "double_click", "triple_click"):
            coord = inp.get("coordinate")
            pos = self.to_screen(coord) if coord else pg.position()
            button = {"right_click": "right", "middle_click": "middle"}.get(name, "left")
            clicks = {"double_click": 2, "triple_click": 3}.get(name, 1)
            self._with_modifiers(inp.get("text"),
                                 lambda: pg.click(pos[0], pos[1], clicks=clicks, interval=0.08, button=button))
            return "OK"
        if name == "left_click_drag":
            sx, sy = self.to_screen(inp["start_coordinate"])
            ex, ey = self.to_screen(inp["coordinate"])

            def drag():
                pg.moveTo(sx, sy)
                pg.mouseDown()
                pg.moveTo(ex, ey, duration=0.4)
                pg.mouseUp()

            self._with_modifiers(inp.get("text"), drag)
            return "OK"
        if name == "mouse_move":
            x, y = self.to_screen(inp["coordinate"])
            pg.moveTo(x, y, duration=0.1)
            return "OK"
        if name == "left_mouse_down":
            pg.mouseDown()
            return "OK"
        if name == "left_mouse_up":
            pg.mouseUp()
            return "OK"
        if name == "cursor_position":
            x, y = pg.position()
            return f"[{round(x * self.scale)}, {round(y * self.scale)}]"
        if name == "scroll":
            coord = inp.get("coordinate")
            if coord:
                x, y = self.to_screen(coord)
                pg.moveTo(x, y)
            amount = int(inp.get("scroll_amount", 3))
            direction = inp.get("scroll_direction", "down")

            def do_scroll():
                if direction in ("up", "down"):
                    pg.scroll(120 * amount * (1 if direction == "up" else -1))
                else:
                    # pyautogui na Windows nie ma prawdziwego przewijania w poziomie,
                    # więc używamy Shift + kółko (działa w większości aplikacji)
                    pg.keyDown("shift")
                    try:
                        pg.scroll(120 * amount * (1 if direction == "left" else -1))
                    finally:
                        pg.keyUp("shift")

            self._with_modifiers(inp.get("text"), do_scroll)
            return "OK"
        if name == "type":
            self._type_text(inp["text"])
            return "OK"
        if name == "key":
            keys = parse_combo(inp["text"])
            for _ in range(int(inp.get("repeat", 1))):
                pg.hotkey(*keys, interval=0.03)
            return "OK"
        if name == "hold_key":
            keys = parse_combo(inp["text"])
            dur = min(float(inp.get("duration", 1)), 300)
            for k in keys:
                pg.keyDown(k)
            time.sleep(dur)
            for k in reversed(keys):
                pg.keyUp(k)
            return "OK"
        if name == "wait":
            time.sleep(min(float(inp.get("duration", 1)), 300))
            return "OK"
        raise ActionError(f"Nieobsługiwana akcja: {name}")


def describe_action(name: str, inp: dict) -> str:
    """Krótki opis akcji po polsku (do logu i okna potwierdzenia)."""
    if name == "screenshot":
        return "📸 zrzut ekranu"
    if name == "zoom":
        return f"🔍 przybliżenie {inp.get('region')}"
    if name.endswith("click"):
        return f"🖱️ {name} {inp.get('coordinate', '(bieżąca pozycja)')}" + (f" + {inp['text']}" if inp.get("text") else "")
    if name == "type":
        t = inp.get("text", "")
        return f"⌨️ pisze: {t[:80]}{'…' if len(t) > 80 else ''}"
    if name == "key":
        return f"⌨️ klawisz: {inp.get('text')}" + (f" ×{inp['repeat']}" if inp.get("repeat", 1) > 1 else "")
    if name == "scroll":
        return f"🖱️ przewiń {inp.get('scroll_direction')} ×{inp.get('scroll_amount')}"
    if name == "wait":
        return f"⏳ czekaj {inp.get('duration')} s"
    return f"{name} {inp}"


READ_ONLY_ACTIONS = {"screenshot", "zoom", "cursor_position", "wait"}
