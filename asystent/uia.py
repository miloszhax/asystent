"""Lista klikalnych elementów aktywnego okna (Windows UI Automation) + numerowanie na zrzucie.

Słabsze, lokalne modele kiepsko trafiają w piksele. Dlatego do zrzutu dodajemy ponumerowane
ramki wokół przycisków, pól i linków, a model może kliknąć "element nr 12" zamiast zgadywać
współrzędne. Gdy UI Automation nie działa (np. gry, niektóre aplikacje), zostaje klikanie
po współrzędnych.
"""
from __future__ import annotations

import sys
import time

INTERESTING = {
    "ButtonControl", "EditControl", "HyperlinkControl", "MenuItemControl", "ListItemControl",
    "TabItemControl", "CheckBoxControl", "RadioButtonControl", "ComboBoxControl", "TreeItemControl",
    "DataItemControl", "SplitButtonControl", "MenuBarControl", "DocumentControl",
}
MAX_ELEMENTS = 90
TIME_LIMIT = 2.0


def list_elements(screen_w: int, screen_h: int) -> list[dict]:
    """Zwraca listę {id, name, type, rect=(l,t,r,b)} w pikselach ekranu. Pusta lista, gdy brak UIA."""
    if sys.platform != "win32":
        return []
    try:
        import uiautomation as auto
    except ImportError:
        return []
    out: list[dict] = []
    start = time.monotonic()
    try:
        roots = [auto.GetForegroundControl()]
        # pasek zadań też jest przydatny (Start, przypięte programy)
        try:
            roots.append(auto.ControlFromHandle(auto.FindWindow("Shell_TrayWnd", None)))
        except Exception:
            pass
        for root in roots:
            if root is None:
                continue
            for ctrl, _depth in auto.WalkControl(root, maxDepth=14):
                if time.monotonic() - start > TIME_LIMIT or len(out) >= MAX_ELEMENTS:
                    break
                try:
                    if ctrl.ControlTypeName not in INTERESTING or ctrl.IsOffscreen:
                        continue
                    r = ctrl.BoundingRectangle
                    if r.width() < 6 or r.height() < 6:
                        continue
                    if r.right <= 0 or r.bottom <= 0 or r.left >= screen_w or r.top >= screen_h:
                        continue
                    name = (ctrl.Name or "").strip().replace("\n", " ")[:60]
                    if not name and ctrl.ControlTypeName not in ("EditControl", "ComboBoxControl"):
                        continue
                    out.append({"id": len(out) + 1, "name": name,
                                "type": ctrl.ControlTypeName.replace("Control", ""),
                                "rect": (max(0, r.left), max(0, r.top), min(screen_w, r.right), min(screen_h, r.bottom))})
                except Exception:
                    continue
    except Exception:
        return out
    return out


def draw_marks(img, elements: list[dict], scale: float):
    """Rysuje ponumerowane ramki na (już zmniejszonym) zrzucie."""
    from PIL import ImageDraw

    d = ImageDraw.Draw(img)
    for e in elements:
        l, t, r, b = (int(v * scale) for v in e["rect"])
        d.rectangle([l, t, r, b], outline=(255, 0, 80), width=2)
        label = str(e["id"])
        w = 8 * len(label) + 4
        d.rectangle([l, t, l + w, t + 14], fill=(255, 0, 80))
        d.text((l + 2, t + 1), label, fill=(255, 255, 255))
    return img


def describe_elements(elements: list[dict]) -> str:
    if not elements:
        return "(brak listy elementów - klikaj po współrzędnych)"
    return "\n".join(f"{e['id']}: {e['type']} \"{e['name']}\"" for e in elements)
