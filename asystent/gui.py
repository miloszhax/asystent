"""Okno aplikacji w stylu Windows 11: menu boczne, strona startowa z kafelkami, jasny/ciemny motyw.

Strony: Start (kafelki), Czat, Notatki, Zadania, Ustawienia.
"""
from __future__ import annotations

import json
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import messagebox, ttk

from . import config, notes, scheduler
from .local_agent import create_agent

PREFS_FILE = config.DATA_DIR / "ustawienia_okna.json"

# Kolory w stylu Windows 11 (Fluent)
THEMES = {
    "dark": {"bg": "#202020", "nav": "#1c1c1c", "card": "#2b2b2b", "text": "#ffffff", "sub": "#c5c5c5",
             "muted": "#9a9a9a", "border": "#3a3a3a", "accent": "#4cc2ff", "sel": "#2d2d2d", "listsel": "#3a3f45",
             "user": "#99ebff", "error": "#ff99a4", "ok": "#6ccb5f"},
    "light": {"bg": "#f3f3f3", "nav": "#ebebeb", "card": "#fbfbfb", "text": "#1a1a1a", "sub": "#5d5d5d",
              "muted": "#8a8a8a", "border": "#e5e5e5", "accent": "#005fb8", "sel": "#dcdcdc", "listsel": "#d6e6f5",
              "user": "#005fb8", "error": "#c42b1c", "ok": "#0f7b0f"},
}
# Kafelki: (klucz, ikona Segoe Fluent/MDL2, ikona zapasowa, tytuł, opis, kolor)
TILES = [
    ("chat", "", "💬", "Czat", "Napisz polecenie", "#0078d4"),
    ("voice", "", "🎙", "Rozmowa", "Mów, odpowiem na głos", "#107c10"),
    ("notes", "", "📝", "Notatki", "Pisz i przeglądaj", "#ca5010"),
    ("dictate", "", "✎", "Dyktowanie", "Mowa → notatka", "#8764b8"),
    ("tasks", "", "⏰", "Zadania", "Zaplanowane na później", "#038387"),
    ("settings", "", "⚙", "Ustawienia", "Głos, motyw, bezpieczeństwo", "#5d5a58"),
]
NAV = [("home", "", "⌂", "Start"), ("chat", "", "💬", "Czat"), ("notes", "", "📝", "Notatki"),
       ("tasks", "", "⏰", "Zadania"), ("settings", "", "⚙", "Ustawienia")]


def _lighten(hex_color: str, amount: float = 0.12) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    r, g, b = (int(c + (255 - c) * amount) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def system_prefers_dark() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def load_prefs() -> dict:
    try:
        return json.loads(PREFS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_prefs(prefs: dict) -> None:
    try:
        PREFS_FILE.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


MIC_DEFAULT = "domyślny (jak w Windows)"


class App:
    def __init__(self):
        from .czasy import Stoper

        stoper = Stoper("okno")
        if sys.platform == "win32":
            try:  # własna ikona na pasku zadań zamiast ikony Pythona
                import ctypes

                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Asystent.App")
            except Exception:
                pass
        self.root = tk.Tk()
        self.root.title("Asystent")
        ico = config.APP_DIR / "asystent.ico"
        if ico.exists() and sys.platform == "win32":
            try:
                self.root.iconbitmap(default=str(ico))
            except tk.TclError:
                pass
        self.root.geometry("980x680")
        self.root.minsize(760, 520)
        self.root.report_callback_exception = self._on_tk_error
        self.ui_q: queue.Queue = queue.Queue()
        self.busy = threading.Event()
        self.current_agent = None
        self.prefs = load_prefs()

        self.var_speak = tk.BooleanVar(value=self.prefs.get("speak", config.SPEAK_REPLIES))
        self.var_supervise = tk.BooleanVar(value=self.prefs.get("supervise", config.CONFIRM_ALL_ACTIONS))
        self.var_hide = tk.BooleanVar(value=self.prefs.get("hide", True))
        self.var_log_conv = tk.BooleanVar(value=self.prefs.get("log_conv", True))
        self.var_theme = tk.StringVar(value=self.prefs.get("theme", "system"))
        config.CONFIRM_ALL_ACTIONS = self.var_supervise.get()

        self.listener = None
        self.conversation = False
        self.dictating = False
        self.note_path = None
        self._save_job = None
        self._notes = []
        self._tasks = []
        self.page = None
        self.has_sv = False

        self._listen_state = None
        self._last_unclear = 0.0
        self._mic_test_stream = None
        self._save_gain_job = None
        self.var_mic = tk.StringVar(value=self.prefs.get("mic") or MIC_DEFAULT)
        self.var_gain = tk.DoubleVar(value=float(self.prefs.get("gain", 1.0)))
        self._gain = self.var_gain.get()  # kopia dla wątku słuchania (zmiennych tkinter nie czytamy z wątków)
        stoper.krok("start Pythona i bibliotek")

        self._setup_fonts()
        self._apply_theme(initial=True)
        stoper.krok("motyw")
        self._build()
        stoper.krok("budowa okna")

        self.agent = create_agent(self)
        stoper.krok("asystent")
        self.recorder = None
        self.speaker = None
        if config.VOICE_ENABLED:
            try:
                from .voice import Recorder, Speaker

                self.recorder = Recorder()
                self.speaker = Speaker()
            except Exception as e:
                self.log(f"Głos niedostępny: {e}", "error")

        self.sched = scheduler.Scheduler(self._run_scheduled, self.busy.is_set)
        self.sched.start()
        self.root.after(100, self._pump)
        self.root.bind("<F9>", lambda e: self.toggle_mic())
        self.root.bind("<F10>", lambda e: self.toggle_conversation())
        self.root.bind("<Escape>", lambda e: self.stop())
        self.refresh_notes()
        self.refresh_tasks()
        self.show_page("home")
        self.log("Cześć! Napisz, co mam zrobić, albo włącz Rozmowę (F10) i po prostu mów. "
                 "Powiedz „zanotuj …”, żeby dopisać coś do notatki, albo „zacznij dyktowanie”. "
                 "„Stop” albo Esc zatrzymuje pracę.", "info")

        def shown():
            from .czasy import since_start

            total = since_start()
            stoper.krok("pokazanie okna")
            stoper.zapisz(f"od uruchomienia start.bat: {total:.1f}s" if total is not None else "")

        self.root.after(50, shown)
        # połączenie z modelem (i wczytanie go do pamięci) w tle - okno nie czeka
        prepare = getattr(self.agent, "prepare", None)
        if prepare:
            threading.Thread(target=self._prepare_agent, args=(prepare,), daemon=True, name="prepare").start()

    def _prepare_agent(self, prepare):
        import time

        t = time.perf_counter()
        try:
            prepare(warm=config.WARM_UP)
        except Exception as e:
            self.log(f"Nie udało się przygotować modelu: {e}", "error")
            return
        try:
            from .czasy import Stoper

            st = Stoper("model w tle")
            st.parts.append(("połączenie i wczytanie modelu", time.perf_counter() - t))
            st.t0 = t
            st.zapisz()
        except Exception:
            pass

    # =====================================================================
    # wygląd
    # =====================================================================
    def _setup_fonts(self):
        fams = set(tkfont.families(self.root))
        base = next((f for f in ("Segoe UI Variable Text", "Segoe UI", "Noto Sans", "DejaVu Sans") if f in fams),
                    "TkDefaultFont")
        disp = next((f for f in ("Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI") if f in fams), base)
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
        self.f_body = (base, 10)
        self.f_small = (base, 9)
        self.f_bold = (base, 10, "bold")
        self.f_title = (disp, 20, "bold")
        self.f_sub = (disp, 13)
        self.f_tile = (disp, 13, "bold")
        self.f_input = (base, 11)
        self.f_note = (base, 11)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            try:
                tkfont.nametofont(name).configure(family=base, size=10)
            except tk.TclError:
                pass

    def icon(self, mdl2: str, fallback: str) -> str:
        return mdl2 if self.icon_font else fallback

    def icon_font_of(self, size: int):
        return (self.icon_font, size) if self.icon_font else (self.f_body[0], size)

    def _theme_name(self) -> str:
        t = self.var_theme.get()
        if t == "system":
            return "dark" if system_prefers_dark() else "light"
        return "dark" if t == "ciemny" else "light"

    def _apply_theme(self, initial: bool = False):
        name = self._theme_name()
        self.c = THEMES[name]
        try:
            import sv_ttk  # motyw Sun Valley = wygląd Windows 11

            sv_ttk.set_theme(name)
            self.has_sv = True
        except Exception:
            style = ttk.Style(self.root)
            if "vista" in style.theme_names():
                style.theme_use("vista")
        self.root.configure(bg=self.c["bg"])
        self._win11_titlebar(name == "dark")
        style = ttk.Style(self.root)
        style.configure("Title.TLabel", background=self.c["bg"], foreground=self.c["text"], font=self.f_title)
        style.configure("Sub.TLabel", background=self.c["bg"], foreground=self.c["sub"], font=self.f_body)
        style.configure("Status.TLabel", background=self.c["nav"], foreground=self.c["muted"], font=self.f_small)
        if not initial:
            self._rebuild()

    def _win11_titlebar(self, dark: bool):
        if sys.platform != "win32":
            return
        try:
            import ctypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            val = ctypes.c_int(1 if dark else 0)  # ciemny pasek tytułu
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
            corner = ctypes.c_int(2)  # zaokrąglone rogi
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        except Exception:
            pass

    def _rebuild(self):
        """Po zmianie motywu budujemy okno od nowa, zachowując treść czatu i notatki."""
        page = self.page
        chat_dump = self.chat.dump("1.0", "end-1c", tag=True, text=True)
        note_text = self.note_text.get("1.0", "end-1c")
        note_modified = self.note_text.edit_modified()
        for w in self.root.winfo_children():
            w.destroy()
        self.page = None
        self._build()
        self.chat.configure(state="normal")
        tags = []
        for kind, value, _idx in chat_dump:
            if kind == "tagon":
                tags.append(value)
            elif kind == "tagoff" and value in tags:
                tags.remove(value)
            elif kind == "text":
                self.chat.insert("end", value, tuple(tags))
        self.chat.configure(state="disabled")
        self._set_note_text(note_text)
        self.note_text.edit_modified(note_modified)
        if self.note_path:
            self.note_title.configure(text=self.note_path.stem)
        if self.dictating:
            self.btn_dict.configure(text="⏺ Zakończ dyktowanie")
        self.refresh_notes()
        self.refresh_tasks()
        self.show_page(page or "home")
        self._update_status()

    # =====================================================================
    # budowa okna
    # =====================================================================
    def _build(self):
        c = self.c
        self.nav = tk.Frame(self.root, bg=c["nav"], width=210)
        self.nav.pack(side="left", fill="y")
        self.nav.pack_propagate(False)
        tk.Label(self.nav, text="Asystent", bg=c["nav"], fg=c["text"], font=self.f_sub, anchor="w",
                 padx=20, pady=18).pack(fill="x")
        self.nav_items = {}
        for key, mdl, fb, label in NAV:
            self.nav_items[key] = self._nav_item(key, self.icon(mdl, fb), label)
        tk.Frame(self.nav, bg=c["nav"]).pack(fill="both", expand=True)
        tk.Label(self.nav, text=f"Model: {config.MODEL}", bg=c["nav"], fg=c["muted"], font=self.f_small,
                 justify="left", anchor="w", padx=20, pady=14, wraplength=180).pack(fill="x")

        right = tk.Frame(self.root, bg=c["bg"])
        right.pack(side="left", fill="both", expand=True)
        bar = tk.Frame(right, bg=c["nav"])
        bar.pack(fill="x", side="bottom")
        self.level = ttk.Progressbar(bar, orient="horizontal", length=90, mode="determinate", maximum=1.0)
        self.level_label = ttk.Label(bar, text="🎙", style="Status.TLabel")
        self.status = ttk.Label(bar, text="Gotowy", style="Status.TLabel", anchor="w", padding=(28, 6))
        self.status.pack(fill="x", side="left", expand=True)
        self.content = tk.Frame(right, bg=c["bg"])
        self.content.pack(fill="both", expand=True, padx=28, pady=(22, 12))

        self.pages = {
            "home": self._build_home(),
            "chat": self._build_chat(),
            "notes": self._build_notes(),
            "tasks": self._build_tasks(),
            "settings": self._build_settings(),
        }

    def _nav_item(self, key, icon, label):
        c = self.c
        row = tk.Frame(self.nav, bg=c["nav"], cursor="hand2")
        row.pack(fill="x", padx=8, pady=1)
        bar = tk.Frame(row, bg=c["nav"], width=3)
        bar.pack(side="left", fill="y", pady=9)
        ic = tk.Label(row, text=icon, bg=c["nav"], fg=c["text"], font=self.icon_font_of(13), width=3)
        ic.pack(side="left", padx=(6, 2), pady=8)
        tx = tk.Label(row, text=label, bg=c["nav"], fg=c["text"], font=self.f_body, anchor="w")
        tx.pack(side="left", fill="x", expand=True)
        widgets = (row, ic, tx)

        def paint(bg):
            for w in widgets:
                w.configure(bg=bg)

        for w in widgets:
            w.bind("<Button-1>", lambda e: self.show_page(key))
            w.bind("<Enter>", lambda e: paint(c["sel"]))
            w.bind("<Leave>", lambda e: paint(c["sel"] if self.page == key else c["nav"]))
        return {"paint": paint, "bar": bar}

    def show_page(self, key: str):
        if key not in self.pages:
            return
        if self.page == "notes" and key != "notes":
            self.save_note_now()
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.page = key
        for k, item in self.nav_items.items():
            active = k == key
            item["paint"](self.c["sel"] if active else self.c["nav"])
            item["bar"].configure(bg=self.c["accent"] if active else self.c["sel"] if active else self.c["nav"])
        if key == "chat":
            self.entry.focus()
        elif key == "notes":
            self.refresh_notes()
        elif key == "tasks":
            self.refresh_tasks()

    def _title(self, parent, text):
        return tk.Label(parent, text=text, bg=self.c["bg"], fg=self.c["text"], font=self.f_title, anchor="w")

    def _subtitle(self, parent, text, **kw):
        return tk.Label(parent, text=text, bg=self.c["bg"], fg=self.c["sub"], font=self.f_body, anchor="w", **kw)

    def _page(self, title: str):
        page = tk.Frame(self.content, bg=self.c["bg"])
        head = tk.Frame(page, bg=self.c["bg"])
        head.pack(fill="x", pady=(0, 14))
        self._title(head, title).pack(side="left")
        return page, head

    def _card(self, parent, **pack):
        frame = tk.Frame(parent, bg=self.c["card"], highlightthickness=1, highlightbackground=self.c["border"])
        frame.pack(**pack)
        return frame

    def _text_widget(self, parent, **kw):
        c = self.c
        frame = tk.Frame(parent, bg=c["card"], highlightthickness=1, highlightbackground=c["border"])
        txt = tk.Text(frame, bg=c["card"], fg=c["text"], insertbackground=c["text"], relief="flat",
                      borderwidth=0, highlightthickness=0, padx=16, pady=12, wrap="word",
                      selectbackground=c["accent"], selectforeground="#ffffff", **kw)
        sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        return frame, txt

    def _listbox(self, parent):
        c = self.c
        return tk.Listbox(parent, bg=c["card"], fg=c["text"], font=self.f_body, relief="flat", borderwidth=0,
                          highlightthickness=0, activestyle="none", selectbackground=c["listsel"],
                          selectforeground=c["text"], exportselection=False)

    # ---------- Start ----------
    def _build_home(self):
        c = self.c
        page = tk.Frame(self.content, bg=c["bg"])
        hour = datetime.now().hour
        greet = "Dzień dobry" if 5 <= hour < 18 else "Dobry wieczór"
        self._title(page, f"{greet}!").pack(anchor="w")
        self._subtitle(page, "W czym mogę pomóc? Wpisz polecenie albo wybierz kafelek.").pack(
            anchor="w", pady=(2, 14))

        ask = tk.Frame(page, bg=c["bg"])
        ask.pack(fill="x", pady=(0, 16))
        self.home_entry = ttk.Entry(ask, font=self.f_input)
        self.home_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.home_entry.bind("<Return>", lambda e: self._send_from_home())
        ttk.Button(ask, text="Zapytaj", style="Accent.TButton", command=self._send_from_home).pack(
            side="left", padx=(8, 0), ipady=2)

        grid = tk.Frame(page, bg=c["bg"])
        grid.pack(fill="both", expand=True)
        cols = 3
        for i in range(cols):
            grid.grid_columnconfigure(i, weight=1, uniform="tile")
        for i in range(2):
            grid.grid_rowconfigure(i, weight=1, uniform="tilerow")
        self.tile_subs = {}
        for i, (key, mdl, fb, title, sub, color) in enumerate(TILES):
            self._tile(grid, key, self.icon(mdl, fb), title, sub, color).grid(
                row=i // cols, column=i % cols, sticky="nsew", padx=5, pady=5)
        return page

    def _tile(self, parent, key, icon, title, sub, color):
        hover = _lighten(color, 0.15)
        tile = tk.Frame(parent, bg=color, cursor="hand2", height=140)
        tile.grid_propagate(False)
        ic = tk.Label(tile, text=icon, bg=color, fg="#ffffff", font=self.icon_font_of(26))
        ic.place(x=20, y=18)
        t = tk.Label(tile, text=title, bg=color, fg="#ffffff", font=self.f_tile, anchor="w")
        t.place(x=20, rely=1.0, y=-60)
        s = tk.Label(tile, text=sub, bg=color, fg="#eeeeee", font=self.f_small, anchor="w")
        s.place(x=20, rely=1.0, y=-32)
        self.tile_subs[key] = (s, sub)
        widgets = (tile, ic, t, s)

        def paint(bg):
            for w in widgets:
                w.configure(bg=bg)

        for w in widgets:
            w.bind("<Enter>", lambda e: paint(hover))
            w.bind("<Leave>", lambda e: paint(color))
            w.bind("<Button-1>", lambda e: self._tile_click(key))
        return tile

    def _tile_click(self, key):
        if key == "voice":
            self.toggle_conversation()
        elif key == "dictate":
            self.toggle_dictation()
        else:
            self.show_page(key)

    def _update_tiles(self):
        if not getattr(self, "tile_subs", None):
            return
        s, base = self.tile_subs["voice"]
        s.configure(text="WŁĄCZONA – słucham" if self.conversation else base)
        s, base = self.tile_subs["dictate"]
        s.configure(text="WŁĄCZONE – mów" if self.dictating else base)

    def _send_from_home(self):
        text = self.home_entry.get().strip()
        if not text:
            return
        self.home_entry.delete(0, "end")
        self.show_page("chat")
        self.send(text)

    # ---------- Czat ----------
    def _build_chat(self):
        c = self.c
        page, head = self._page("Czat")
        ttk.Button(head, text="Nowa rozmowa", command=self.new_chat).pack(side="right")
        bottom = tk.Frame(page, bg=c["bg"])
        bottom.pack(fill="x", side="bottom", pady=(12, 0))
        frame, self.chat = self._text_widget(page, font=self.f_body, state="disabled", spacing3=4)
        frame.pack(fill="both", expand=True)
        self.chat.tag_config("user_head", foreground=c["user"], font=self.f_bold, spacing1=12)
        self.chat.tag_config("asst_head", foreground=c["accent"], font=self.f_bold, spacing1=12)
        self.chat.tag_config("user", foreground=c["text"])
        self.chat.tag_config("assistant", foreground=c["text"])
        self.chat.tag_config("action", foreground=c["muted"], font=self.f_small, lmargin1=18, lmargin2=18)
        self.chat.tag_config("info", foreground=c["ok"], spacing1=6)
        self.chat.tag_config("error", foreground=c["error"], spacing1=6)

        self.entry = ttk.Entry(bottom, font=self.f_input)
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", lambda e: self.send())
        self.btn_mic = ttk.Button(bottom, text="🎤 Mów", command=self.toggle_mic)
        self.btn_mic.pack(side="left", padx=(8, 0), ipady=2)
        ttk.Button(bottom, text="Wyślij", style="Accent.TButton", command=self.send).pack(
            side="left", padx=(8, 0), ipady=2)
        ttk.Button(bottom, text="Stop", command=self.stop).pack(side="left", padx=(8, 0), ipady=2)
        return page

    # ---------- Notatki ----------
    def _build_notes(self):
        c = self.c
        page, head = self._page("Notatki")
        self.btn_dict = ttk.Button(head, text="🎤 Dyktuj", command=self.toggle_dictation)
        self.btn_dict.pack(side="right")
        ttk.Button(head, text="Folder", command=self.open_notes).pack(side="right", padx=(0, 8))
        ttk.Button(head, text="Usuń", command=self.delete_note).pack(side="right", padx=(0, 8))
        ttk.Button(head, text="Nowa notatka", style="Accent.TButton",
                   command=self.create_note).pack(side="right", padx=(0, 8))

        body = tk.Frame(page, bg=c["bg"])
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=c["card"], width=230, highlightthickness=1, highlightbackground=c["border"])
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.notes_list = self._listbox(left)
        self.notes_list.pack(fill="both", expand=True, padx=6, pady=6)
        self.notes_list.bind("<<ListboxSelect>>", self._on_note_select)

        right = tk.Frame(body, bg=c["bg"])
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.note_title = tk.Label(right, text="Nowa notatka – po prostu zacznij pisać", bg=c["bg"], fg=c["text"],
                                   font=self.f_sub, anchor="w")
        self.note_title.pack(fill="x", pady=(0, 6))
        self.note_info = tk.Label(right, text="Zapis automatyczny", bg=c["bg"], fg=c["muted"], font=self.f_small,
                                  anchor="w")
        self.note_info.pack(fill="x", side="bottom", pady=(4, 0))
        frame, self.note_text = self._text_widget(right, font=self.f_note, undo=True)
        frame.pack(fill="both", expand=True)
        self.note_text.bind("<<Modified>>", self._on_note_modified)
        return page

    # ---------- Zadania ----------
    def _build_tasks(self):
        page, head = self._page("Zadania")
        ttk.Button(head, text="Odśwież", command=self.refresh_tasks).pack(side="right")
        ttk.Button(head, text="Usuń", command=self._task_delete).pack(side="right", padx=(0, 8))
        ttk.Button(head, text="Uruchom teraz", style="Accent.TButton",
                   command=self._task_run_now).pack(side="right", padx=(0, 8))
        card = self._card(page, fill="both", expand=True)
        self.tasks_list = self._listbox(card)
        self.tasks_list.pack(fill="both", expand=True, padx=8, pady=8)
        self._subtitle(page, "Nowe zadanie dodasz w czacie, np.: „Codziennie o 8:00 sprawdź kurs euro i zapisz do "
                             "notatki”. Zadania działają, gdy aplikacja jest włączona.",
                       wraplength=640, justify="left").pack(fill="x", pady=(10, 0))
        return page

    def refresh_tasks(self):
        if not hasattr(self, "tasks_list"):
            return
        self._tasks = scheduler.load_tasks()
        self.tasks_list.delete(0, "end")
        for t in self._tasks:
            self.tasks_list.insert("end", "  " + scheduler.describe(t))
        if not self._tasks:
            self.tasks_list.insert("end", "  Brak zaplanowanych zadań.")

    def _selected_task(self):
        sel = self.tasks_list.curselection()
        if sel and sel[0] < len(self._tasks):
            return self._tasks[sel[0]]
        return None

    def _task_delete(self):
        t = self._selected_task()
        if t:
            scheduler.delete_task(t["id"])
            self.refresh_tasks()

    def _task_run_now(self):
        t = self._selected_task()
        if t:
            self.show_page("chat")
            self._run_scheduled(t)

    # ---------- Ustawienia ----------
    def _build_settings(self):
        c = self.c
        page, _head = self._page("Ustawienia")

        def section(title):
            card = self._card(page, fill="x", pady=(0, 10))
            tk.Label(card, text=title, bg=c["card"], fg=c["text"], font=self.f_bold, anchor="w").pack(
                fill="x", padx=16, pady=(12, 4))
            return card

        def switch(card, text, var):
            row = tk.Frame(card, bg=c["card"])
            row.pack(fill="x", padx=16, pady=3)
            tk.Label(row, text=text, bg=c["card"], fg=c["text"], font=self.f_body, anchor="w").pack(side="left")
            kw = {"style": "Switch.TCheckbutton"} if self.has_sv else {}
            ttk.Checkbutton(row, variable=var, command=self._prefs_changed, **kw).pack(side="right")

        s = section("Wygląd")
        row = tk.Frame(s, bg=c["card"])
        row.pack(fill="x", padx=16, pady=(4, 12))
        tk.Label(row, text="Motyw (system = taki jak w Windows)", bg=c["card"], fg=c["text"],
                 font=self.f_body).pack(side="left")
        combo = ttk.Combobox(row, textvariable=self.var_theme, values=("system", "jasny", "ciemny"),
                             state="readonly", width=12)
        combo.pack(side="right")
        combo.bind("<<ComboboxSelected>>", lambda e: (self._prefs_changed(), self.root.after(10, self._apply_theme)))

        s = section("Głos i rozmowa")
        switch(s, "Czytaj odpowiedzi na głos (także w czacie)", self.var_speak)
        switch(s, "Zapisuj rozmowę do notatki dnia", self.var_log_conv)
        row = tk.Frame(s, bg=c["card"])
        row.pack(fill="x", padx=16, pady=(8, 2))
        tk.Label(row, text="Mikrofon", bg=c["card"], fg=c["text"], font=self.f_body).pack(side="left")
        ttk.Button(row, text="Sprawdź (5 s)", command=self.mic_test).pack(side="right", padx=(8, 0))
        self.mic_combo = ttk.Combobox(row, textvariable=self.var_mic, state="readonly", width=38,
                                      values=(MIC_DEFAULT,), postcommand=self._fill_mics)
        self.mic_combo.pack(side="right")
        self.mic_combo.bind("<<ComboboxSelected>>", lambda e: self._mic_changed())
        row = tk.Frame(s, bg=c["card"])
        row.pack(fill="x", padx=16, pady=(2, 12))
        self.mic_test_label = tk.Label(row, text="Kliknij „Sprawdź” i mów - pasek ma się ruszać.",
                                       bg=c["card"], fg=c["sub"], font=self.f_small, anchor="w")
        self.mic_test_label.pack(side="left")
        self.mic_test_bar = ttk.Progressbar(row, orient="horizontal", length=160, mode="determinate", maximum=1.0)
        self.mic_test_bar.pack(side="right")
        row = tk.Frame(s, bg=c["card"])
        row.pack(fill="x", padx=16, pady=(0, 12))
        tk.Label(row, text="Czułość mikrofonu (podgłośnienie)", bg=c["card"], fg=c["text"],
                 font=self.f_body).pack(side="left")
        self.gain_label = tk.Label(row, text="", bg=c["card"], fg=c["sub"], font=self.f_body, width=5)
        self.gain_label.pack(side="right")
        ttk.Scale(row, from_=1, to=30, variable=self.var_gain, length=220,
                  command=lambda v: self._gain_changed()).pack(side="right", padx=(0, 8))
        self._gain_label_update()

        s = section("Bezpieczeństwo")
        switch(s, "Pytaj o zgodę przed każdym kliknięciem", self.var_supervise)
        switch(s, "Chowaj okno, gdy asystent klika", self.var_hide)
        tk.Frame(s, bg=c["card"], height=8).pack()

        s = section("Model AI")
        tk.Label(s, text=f"Dostawca: {config.PROVIDER}     Model: {config.MODEL}\n"
                         "Zmienisz to w pliku .env (ASYSTENT_DOSTAWCA, ASYSTENT_MODEL).",
                 bg=c["card"], fg=c["sub"], font=self.f_body, justify="left", anchor="w").pack(
            fill="x", padx=16, pady=(0, 12))
        return page

    def _prefs_changed(self):
        config.CONFIRM_ALL_ACTIONS = self.var_supervise.get()
        self.prefs.update(speak=self.var_speak.get(), supervise=self.var_supervise.get(),
                          hide=self.var_hide.get(), log_conv=self.var_log_conv.get(), theme=self.var_theme.get(),
                          mic="" if self.var_mic.get() == MIC_DEFAULT else self.var_mic.get(),
                          gain=round(self.var_gain.get(), 1))
        save_prefs(self.prefs)

    def _on_tk_error(self, exc, val, tb):
        import traceback

        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            with (config.LOG_DIR / "bledy.txt").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now()}\n{text}\n")
        except Exception:
            pass
        self.log(f"Błąd w aplikacji: {val} (szczegóły w dane/logi/bledy.txt)", "error")

    # =====================================================================
    # wątki -> UI
    # =====================================================================
    def _pump(self):
        try:
            while True:
                fn = self.ui_q.get_nowait()
                fn()
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _on_ui(self, fn):
        if threading.current_thread() is threading.main_thread():
            fn()
        else:
            self.ui_q.put(fn)

    def _call_ui_and_wait(self, fn):
        if threading.current_thread() is threading.main_thread():
            return fn()
        box, done = {}, threading.Event()

        def wrapper():
            try:
                box["v"] = fn()
            finally:
                done.set()

        self.ui_q.put(wrapper)
        done.wait()
        return box.get("v")

    # =====================================================================
    # interfejs dla agenta
    # =====================================================================
    def log(self, text: str, kind: str = "info"):
        def do():
            self.chat.configure(state="normal")
            if kind == "user":
                self.chat.insert("end", "Ty\n", ("user_head",))
            elif kind == "assistant":
                self.chat.insert("end", "Asystent\n", ("asst_head",))
            self.chat.insert("end", text.strip() + "\n", (kind,))
            self.chat.configure(state="disabled")
            self.chat.see("end")

        self._on_ui(do)

    def confirm(self, action: str, reason: str) -> bool:
        def ask():
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            ok = messagebox.askyesno("Asystent prosi o zgodę", f"{action}\n\nPowód: {reason}\n\nCzy mogę to zrobić?",
                                     parent=self.root)
            self.root.attributes("-topmost", False)
            if getattr(self, "_hidden_for_screen", False):
                self.root.iconify()
                self.root.update()
            return ok

        ok = self._call_ui_and_wait(ask)
        self.log(f"Zgoda: {'TAK' if ok else 'NIE'} – {action}", "info")
        return bool(ok)

    def confirm_actions(self, descriptions: list[str]) -> bool:
        return self.confirm("Wykonam na ekranie:\n" + "\n".join(descriptions), "tryb nadzoru")

    # =====================================================================
    # czat i praca asystenta
    # =====================================================================
    def send(self, text: str | None = None, from_voice: bool = False):
        text = (text if text is not None else self.entry.get()).strip()
        if not text:
            return
        if self.busy.is_set():
            self.log("Poczekaj, aż skończę (albo powiedz „stop” / naciśnij Stop).", "info")
            return
        self.entry.delete(0, "end")
        self.log(("🗣 " if from_voice else "") + text, "user")
        if self.var_log_conv.get():
            self._log_conv("Ty", text)
        if self.page == "home":
            self.show_page("chat")
        self._start_job(self.agent, text, speak=from_voice and self.conversation, log_reply=True)

    def _start_job(self, agent, text: str, on_done=None, speak: bool = False, log_reply: bool = False):
        self.busy.set()
        self.current_agent = agent
        self._update_status()
        speak = speak or self.var_speak.get()  # zmienne okna czytamy tu, w wątku okna
        log_reply = log_reply and self.var_log_conv.get()

        def work():
            reply = ""
            try:
                reply = agent.run(text)
            except Exception as e:
                self.log(f"Nieoczekiwany błąd: {e}", "error")
            finally:
                self.busy.clear()
                self.current_agent = None
                self._on_ui(self._job_finished)
                if reply and self.speaker and speak:
                    self.speaker.say(reply)
                if reply and log_reply:
                    self._log_conv("Asystent", reply)
                self._on_ui(self.refresh_notes)
                self._on_ui(self.refresh_tasks)
                if on_done:
                    on_done(reply)

        threading.Thread(target=work, daemon=True).start()

    def screen_needed(self):
        """Wołane przez asystenta tuż przed zrzutem ekranu lub kliknięciem: chowamy okno,
        żeby nie zasłaniało ekranu. Wraca samo po zakończeniu polecenia."""
        def hide():  # wykonywane w wątku okna (zmienne tkinter tylko tam)
            if not self.var_hide.get() or getattr(self, "_hidden_for_screen", False):
                return False
            self._hidden_for_screen = True
            self.root.iconify()
            self.root.update()
            return True

        if self._call_ui_and_wait(hide):
            import time

            time.sleep(0.4)  # animacja minimalizowania

    def _job_finished(self):
        self._update_status()
        if getattr(self, "_hidden_for_screen", False):
            self._hidden_for_screen = False
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()

    def stop(self):
        if self.current_agent:
            self.current_agent.stop()
            self.status.configure(text="Zatrzymuję…")

    def new_chat(self):
        if self.busy.is_set():
            return
        self.agent.reset()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.log("Nowa rozmowa.", "info")

    def toggle_mic(self):
        if not self.recorder:
            self.log("Mikrofon niedostępny (uruchom start.bat, żeby doinstalować pakiety głosu).", "error")
            return
        if not self.recorder.recording:
            try:
                self.recorder.device = self._mic_device()
                self.recorder.gain = self._gain
                self.recorder.start()
            except Exception as e:
                self.log(f"Nie mogę włączyć mikrofonu: {e}", "error")
                return
            self.btn_mic.configure(text="⏺ Koniec")
            self.status.configure(text="Słucham… (kliknij ponownie albo F9, aby zakończyć)")
            return
        audio = self.recorder.stop()
        self.btn_mic.configure(text="🎤 Mów")
        self.status.configure(text="Rozpoznaję mowę…")

        def work():
            from .voice import transcribe

            try:
                text = transcribe(audio)
            except Exception as e:
                self.log(f"Błąd rozpoznawania mowy: {e}", "error")
                text = ""
            self._on_ui(self._update_status)
            if text:
                self._on_ui(lambda: self.send(text))
            else:
                self.log("Nic nie usłyszałem.", "info")

        threading.Thread(target=work, daemon=True).start()

    def open_notes(self):
        from .tools import open_target

        open_target(str(config.NOTES_DIR))

    # =====================================================================
    # notatki
    # =====================================================================
    def refresh_notes(self):
        if not hasattr(self, "notes_list"):
            return
        self._notes = notes.list_notes()
        self.notes_list.delete(0, "end")
        for p in self._notes:
            self.notes_list.insert("end", "  " + p.stem)
        if self.note_path in self._notes:
            i = self._notes.index(self.note_path)
            self.notes_list.selection_clear(0, "end")
            self.notes_list.selection_set(i)
            if not self.note_text.edit_modified():
                self._reload_note_if_changed()

    def _reload_note_if_changed(self):
        text = notes.read(self.note_path)
        if text != self.note_text.get("1.0", "end-1c"):
            self._set_note_text(text)

    def _set_note_text(self, text: str):
        self.note_text.delete("1.0", "end")
        self.note_text.insert("1.0", text)
        self.note_text.edit_modified(False)
        self.note_text.edit_reset()

    def open_note(self, path):
        self.save_note_now()
        self.note_path = path
        self.note_title.configure(text=path.stem)
        self._set_note_text(notes.read(path))
        self.refresh_notes()

    def _on_note_select(self, _event=None):
        sel = self.notes_list.curselection()
        if sel and sel[0] < len(self._notes) and self._notes[sel[0]] != self.note_path:
            self.open_note(self._notes[sel[0]])

    def create_note(self, title: str | None = None):
        path = notes.new_note(title)
        self.open_note(path)
        self.show_page("notes")
        self.note_text.focus()
        return path

    def delete_note(self):
        if not self.note_path:
            return
        if not messagebox.askyesno("Usunąć notatkę?", f"Usunąć „{self.note_path.stem}”?", parent=self.root):
            return
        try:
            self.note_path.unlink()
        except OSError as e:
            messagebox.showerror("Błąd", str(e), parent=self.root)
            return
        self.note_path = None
        self.note_title.configure(text="Nowa notatka – po prostu zacznij pisać")
        self._set_note_text("")
        self.refresh_notes()

    def _on_note_modified(self, _event=None):
        if not self.note_text.edit_modified():
            return
        if self.note_path is None:
            text = self.note_text.get("1.0", "end-1c")
            self.note_path = notes.new_note()
            self.note_title.configure(text=self.note_path.stem)
            notes.write(self.note_path, text)
            self.refresh_notes()
        self.note_info.configure(text="Zapisuję…")
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(800, self.save_note_now)

    def save_note_now(self):
        if self._save_job:
            self.root.after_cancel(self._save_job)
            self._save_job = None
        if self.note_path and self.note_text.edit_modified():
            notes.write(self.note_path, self.note_text.get("1.0", "end-1c"))
            self.note_text.edit_modified(False)
            self.note_info.configure(text=f"Zapisano {datetime.now():%H:%M:%S}")

    def _ensure_note(self, title_hint: str = "dyktowanie"):
        if self.note_path is None or not self.note_path.exists():
            self.create_note(f"{title_hint} {datetime.now():%Y-%m-%d %H%M}")
        return self.note_path

    def append_to_note(self, text: str, new_line: bool = False):
        self._ensure_note()
        end = self.note_text.get("1.0", "end-1c")
        sep = ""
        if end:
            sep = "\n" if new_line else ("" if end.endswith(("\n", " ")) else " ")
        self.note_text.insert("end", sep + text)
        self.note_text.see("end")
        self.note_text.edit_modified(True)
        self.save_note_now()

    def _log_conv(self, who: str, text: str):
        try:
            notes.log_conversation(who, text)
        except OSError:
            pass

    # =====================================================================
    # głos: rozmowa i dyktowanie
    # =====================================================================
    def _ensure_listener(self) -> bool:
        if self.listener and self.listener.is_alive():
            return True
        if not config.VOICE_ENABLED:
            self.log("Głos jest wyłączony w ustawieniach (.env: ASYSTENT_GLOS=1).", "error")
            return False
        try:
            from .voice import ContinuousListener
            import sounddevice  # noqa: F401
        except Exception as e:
            self.log(f"Mikrofon niedostępny: {e}. Uruchom start.bat, żeby doinstalować pakiety głosu.", "error")
            return False
        self._stop_mic_test()
        holder = []
        self.listener = ContinuousListener(
            on_text=lambda t: self._on_ui(lambda: self.handle_speech(t)),
            is_paused=lambda: bool(self.speaker and self.speaker.busy),
            on_state=lambda st: self._on_ui(lambda: self._listener_state(holder[0] if holder else None, st)),
            on_level=lambda v: self._on_ui(lambda: self._show_level(v)),
            on_error=lambda t: self.log(t, "error"),
            on_heard=lambda t: self._on_ui(lambda: self._heard(t)),
            device=self._mic_device(),
            on_progress=lambda t, chat=False: self._on_ui(lambda: self._speech_progress(t, chat)),
            gain=lambda: self._gain,
        )
        holder.append(self.listener)
        self.listener.start()
        return True

    def _listener_state(self, listener, st: str):
        if st == "off" and listener is not None and listener is self.listener:
            # słuchanie skończyło się samo (np. błąd mikrofonu) - wyłączamy przełączniki, żeby dało się włączyć ponownie
            self.listener = None
            if self.conversation:
                self.conversation = False
                self.log("Rozmowa głosowa wyłączona - mikrofon przestał działać (opis wyżej).", "error")
            if self.dictating:
                self.toggle_dictation()
        self._update_status(st)

    # ---------- mikrofon ----------
    def _mic_device(self):
        name = self.var_mic.get()
        if not name or name == MIC_DEFAULT:
            return None
        try:
            from .voice import find_microphone

            return find_microphone(name)
        except Exception:
            return None

    def _fill_mics(self):
        try:
            from .voice import list_microphones

            names = [n for _, n in list_microphones()]
        except Exception as e:
            names = []
            self.log(f"Nie mogę odczytać listy mikrofonów: {e}", "error")
        self.mic_combo.configure(values=[MIC_DEFAULT] + names)

    def _mic_changed(self):
        self._prefs_changed()
        if self.listener and self.listener.is_alive():  # słuchamy - przełączamy na nowy mikrofon
            self.listener.stop()
            self.listener = None
            self._ensure_listener()
        self.log(f"Mikrofon: {self.var_mic.get()}", "info")

    def _gain_label_update(self):
        try:
            self.gain_label.configure(text=f"x{self.var_gain.get():.0f}")
        except (tk.TclError, AttributeError):
            pass

    def _gain_changed(self):
        self._gain = float(self.var_gain.get())
        self._gain_label_update()
        if self._save_gain_job:
            self.root.after_cancel(self._save_gain_job)
        self._save_gain_job = self.root.after(600, self._prefs_changed)

    def _show_level(self, v: float):
        try:
            self.level.configure(value=v)
        except tk.TclError:
            pass

    def _speech_progress(self, text: str, chat: bool):
        self._load_text = text
        if chat:
            self.log(text, "info")
        self._update_status()

    def _heard(self, text: str):
        """Każda rozpoznana wypowiedź - pusta też, żeby było widać, że mikrofon działa."""
        import time

        if not text.strip(" .,!?"):
            if time.monotonic() - self._last_unclear > 20:
                self._last_unclear = time.monotonic()
                self.log("Słyszę dźwięk, ale nie rozpoznałem słów. Mów wyraźniej albo bliżej mikrofonu.", "info")

    def mic_test(self):
        """5 sekund podglądu głośności wybranego mikrofonu (bez rozpoznawania mowy)."""
        if self.listener and self.listener.is_alive():
            self.mic_test_label.configure(text="Mikrofon jest już używany przez rozmowę - patrz pasek na dole.")
            return
        self._stop_mic_test()
        try:
            import numpy as np
            from .voice import level, open_input

            peak = [0.0]
            gain = self._gain

            def cb(indata, frames, time_info, status):
                rms = float(np.sqrt(np.mean(np.square(indata))))
                peak[0] = max(peak[0], rms)
                self._on_ui(lambda: self.mic_test_bar.configure(value=level(min(1.0, rms * gain))))

            stream, _rate = open_input(cb, self._mic_device(), blocksize=1600)
            stream.start()
        except Exception as e:
            from .voice import MIC_HELP, log_error

            log_error(f"test mikrofonu: {type(e).__name__}: {e}")
            self.mic_test_label.configure(text=f"Nie mogę otworzyć mikrofonu ({e}).")
            self.log("Nie mogę otworzyć mikrofonu. " + MIC_HELP, "error")
            return
        self._mic_test_stream = stream
        self.mic_test_label.configure(text="Mów teraz…")

        def finish():
            if self._mic_test_stream is not stream:
                return
            self._stop_mic_test()
            loud = peak[0] * gain
            if peak[0] < 0.0003:
                msg = "Cisza - ten mikrofon nic nie przesyła. Wybierz inny z listy."
            elif loud < 0.08:
                # automatycznie podgłaśniamy tak, żeby mowa miała dobrą głośność
                new = max(1.0, min(30.0, round(0.15 / peak[0])))
                if new <= gain:
                    self.mic_test_label.configure(text="Nawet przy największej czułości jest cicho - wybierz inny "
                                                       "mikrofon albo podgłośnij go w ustawieniach dźwięku Windows.")
                    return
                self.var_gain.set(new)
                self._gain_changed()
                msg = f"Było cicho - podgłośniłem mikrofon (czułość x{new:.0f}). Kliknij „Sprawdź” jeszcze raz."
            else:
                msg = "Działa! Mikrofon dobrze cię słyszy."
            self.mic_test_label.configure(text=msg)

        self.root.after(5000, finish)

    def _stop_mic_test(self):
        stream, self._mic_test_stream = self._mic_test_stream, None
        if stream:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        try:
            self.mic_test_bar.configure(value=0)
        except (tk.TclError, AttributeError):
            pass

    def _stop_listener_if_unused(self):
        if not self.conversation and not self.dictating and self.listener:
            self.listener.stop()
            self.listener = None
            self._update_status()

    def toggle_conversation(self):
        if self.conversation:
            self.conversation = False
            self._stop_listener_if_unused()
            self.log("Rozmowa głosowa wyłączona.", "info")
            self._update_status()
            return
        if not self._ensure_listener():
            return
        self.conversation = True
        self.log("Rozmowa głosowa włączona – mów normalnie, odpowiem na głos.", "info")
        self._update_status()

    def toggle_dictation(self):
        if self.dictating:
            self.dictating = False
            self.btn_dict.configure(text="🎤 Dyktuj")
            self.save_note_now()
            self._stop_listener_if_unused()
            self.log("Koniec dyktowania.", "info")
            self._update_status()
            return
        if not self._ensure_listener():
            return
        self.dictating = True
        self._ensure_note()
        self.show_page("notes")
        self.btn_dict.configure(text="⏺ Zakończ dyktowanie")
        self.log(f"Dyktowanie do notatki „{self.note_path.stem}”. Powiedz „koniec dyktowania”, aby zakończyć.", "info")
        self._update_status()

    def handle_speech(self, text: str):
        action, body = notes.route(text, self.dictating)
        if action == "stop":
            if self.current_agent:
                self.stop()
            elif self.dictating:
                self.toggle_dictation()
            self.log("🗣 stop", "user")
        elif action == "dictation_on":
            if not self.dictating:
                self.toggle_dictation()
        elif action == "dictation_off":
            if self.dictating:
                self.toggle_dictation()
        elif action == "new_note":
            path = self.create_note(body or None)
            self._say(f"Utworzyłem notatkę {path.stem}.")
        elif action == "note":
            if body:
                self.append_to_note(body, new_line=not self.dictating)
                if not self.dictating:
                    self.log(f"📝 Zanotowano: {body}", "info")
                    self._say("Zanotowałem.")
        elif action == "ask" and self.conversation:
            self.send(body, from_voice=True)

    def _say(self, text: str):
        if self.speaker and self.conversation:
            self.speaker.say(text)

    def _update_status(self, listener_state: str | None = None):
        if listener_state is not None:
            self._listen_state = listener_state
        listener_state = self._listen_state if (self.listener or listener_state == "off") else None
        parts = []
        if self.busy.is_set():
            parts.append("Pracuję…")
        if self.dictating:
            parts.append(f"⏺ Dyktowanie do „{self.note_path.stem if self.note_path else ''}”")
        if self.conversation:
            parts.append("🗣 Rozmowa włączona")
        listening = bool(self.listener) and (self.conversation or self.dictating)
        if listening:
            parts.append({"loading": getattr(self, "_load_text", "") or "ładuję rozpoznawanie mowy…",
                          "hearing": "🔴 słyszę cię…",
                          "thinking": "rozpoznaję mowę…",
                          "listening": "🎙 słucham",
                          "off": "mikrofon wyłączony"}.get(listener_state, "włączam mikrofon…"))
        self.status.configure(text="  ·  ".join(parts) or "Gotowy")
        if listening and listener_state != "off":
            if not self.level.winfo_ismapped():
                self.level.pack(side="right", padx=(0, 28))
                self.level_label.pack(side="right", padx=(0, 6))
        elif self.level.winfo_ismapped():
            self.level.pack_forget()
            self.level_label.pack_forget()
            self.level.configure(value=0)
        self._update_tiles()

    # =====================================================================
    # zadania zaplanowane
    # =====================================================================
    def show_tasks(self):
        self.show_page("tasks")

    def _run_scheduled(self, task: dict):
        if self.busy.is_set():
            self.log(f"Zadanie „{task['title']}” czeka – jestem zajęty.", "info")
            return
        self.log(f"⏰ Zadanie zaplanowane: {task['title']}", "info")
        agent = create_agent(self, unattended=True, allow_risky=task.get("allow_risky", False))

        def done(reply: str):
            path = config.LOG_DIR / f"{datetime.now():%Y-%m-%d_%H%M}_{task['id']}.md"
            path.write_text(f"# {task['title']}\n\nPolecenie: {task['prompt']}\n\n{reply}\n", encoding="utf-8")
            self.log(f"Wynik zadania zapisany: {path}", "info")

        self._on_ui(lambda: self._start_job(agent, task["prompt"], done))

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()

    def _on_close(self):
        if scheduler.load_tasks() and not messagebox.askyesno(
                "Zamknąć?", "Zadania zaplanowane działają tylko, gdy aplikacja jest uruchomiona. Zamknąć mimo to?"):
            return
        self.save_note_now()
        self._stop_mic_test()
        if self.listener:
            self.listener.stop()
        self.sched.stop()
        self.root.destroy()
