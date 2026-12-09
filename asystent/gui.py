"""Okno aplikacji (tkinter): czat, notatki, rozmowa głosowa, dyktowanie, zadania."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, scrolledtext, ttk

from . import config, notes, scheduler
from .local_agent import create_agent

COLORS = {"user": "#1a4d8f", "assistant": "#111111", "action": "#777777", "info": "#2e7d32", "error": "#c62828"}


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Asystent")
        self.root.geometry("560x720")
        self.root.report_callback_exception = self._on_tk_error
        self.ui_q: queue.Queue = queue.Queue()
        self.busy = threading.Event()
        self.current_agent = None

        self.var_speak = tk.BooleanVar(value=config.SPEAK_REPLIES)
        self.var_supervise = tk.BooleanVar(value=config.CONFIRM_ALL_ACTIONS)
        self.var_hide = tk.BooleanVar(value=True)
        self.var_log_conv = tk.BooleanVar(value=True)
        self.listener = None          # ciągłe słuchanie (rozmowa / dyktowanie)
        self.conversation = False     # tryb rozmowy głosowej
        self.dictating = False        # tryb dyktowania do notatki
        self.note_path = None         # otwarta notatka
        self._save_job = None
        self._build()

        self.agent = create_agent(self)
        self.root.title(f"Asystent ({config.PROVIDER}: {config.MODEL})")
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
        self.log("Cześć! Napisz, co mam zrobić, albo włącz 🗣 Rozmowa (F10) i po prostu mów - będę słuchać "
                 "i odpowiadać na głos. W zakładce Notatki możesz pisać i dyktować (🎤 Dyktuj albo powiedz "
                 "„zacznij dyktowanie”). Powiedz „zanotuj …”, żeby dopisać coś do notatki. "
                 "„Stop” albo Esc zatrzymuje pracę.", "info")

    def _on_tk_error(self, exc, val, tb):
        import traceback

        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            (config.LOG_DIR / "bledy.txt").open("a", encoding="utf-8").write(f"{datetime.now()}\n{text}\n")
        except Exception:
            pass
        self.log(f"Błąd w aplikacji: {val} (szczegóły w dane/logi/bledy.txt)", "error")

    # ---------- budowa okna ----------
    def _build(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=6, pady=4)
        self.btn_conv = tk.Button(top, text="🗣 Rozmowa: WYŁ", command=self.toggle_conversation,
                                  relief="raised", padx=6)
        self.btn_conv.pack(side="left")
        ttk.Button(top, text="Nowa rozmowa", command=self.new_chat).pack(side="left", padx=4)
        ttk.Button(top, text="Zadania", command=self.show_tasks).pack(side="left")
        ttk.Checkbutton(top, text="Czytaj na głos", variable=self.var_speak).pack(side="right")

        opts = ttk.Frame(self.root)
        opts.pack(fill="x", padx=6)
        ttk.Checkbutton(opts, text="Pytaj przed każdym kliknięciem",
                        variable=self.var_supervise, command=self._sync_opts).pack(side="left")
        ttk.Checkbutton(opts, text="Zapisuj rozmowę do notatek", variable=self.var_log_conv).pack(side="left", padx=8)
        ttk.Checkbutton(opts, text="Chowaj okno", variable=self.var_hide).pack(side="right")

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=6, pady=4)

        # --- zakładka Czat ---
        chat_tab = ttk.Frame(self.tabs)
        self.tabs.add(chat_tab, text="  Czat  ")
        self.chat = scrolledtext.ScrolledText(chat_tab, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.chat.pack(fill="both", expand=True)
        for k, c in COLORS.items():
            self.chat.tag_config(k, foreground=c)
        self.chat.tag_config("user", font=("Segoe UI", 10, "bold"))
        self.chat.tag_config("action", font=("Segoe UI", 9))
        bottom = ttk.Frame(chat_tab)
        bottom.pack(fill="x", pady=(6, 0))
        self.entry = ttk.Entry(bottom, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.send())
        self.btn_mic = ttk.Button(bottom, text="🎤", width=4, command=self.toggle_mic)
        self.btn_mic.pack(side="left", padx=3)
        ttk.Button(bottom, text="Wyślij", command=self.send).pack(side="left")
        ttk.Button(bottom, text="⏹", width=3, command=self.stop).pack(side="left", padx=3)

        # --- zakładka Notatki ---
        notes_tab = ttk.Frame(self.tabs)
        self.tabs.add(notes_tab, text="  Notatki  ")
        left = ttk.Frame(notes_tab)
        left.pack(side="left", fill="y")
        self.notes_list = tk.Listbox(left, width=24, font=("Segoe UI", 9), exportselection=False)
        self.notes_list.pack(fill="y", expand=True)
        self.notes_list.bind("<<ListboxSelect>>", self._on_note_select)
        lb = ttk.Frame(left)
        lb.pack(fill="x", pady=(4, 0))
        ttk.Button(lb, text="Nowa", width=6, command=self.create_note).pack(side="left")
        ttk.Button(lb, text="Usuń", width=6, command=self.delete_note).pack(side="left", padx=2)
        ttk.Button(lb, text="Folder", width=6, command=self.open_notes).pack(side="left")

        right = ttk.Frame(notes_tab)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        head = ttk.Frame(right)
        head.pack(fill="x")
        self.note_title = ttk.Label(head, text="(wybierz albo utwórz notatkę)", font=("Segoe UI", 10, "bold"))
        self.note_title.pack(side="left")
        self.btn_dict = tk.Button(head, text="🎤 Dyktuj", command=self.toggle_dictation, padx=6)
        self.btn_dict.pack(side="right")
        self.note_text = scrolledtext.ScrolledText(right, wrap="word", undo=True, font=("Segoe UI", 11))
        self.note_text.pack(fill="both", expand=True, pady=(4, 0))
        self.note_text.bind("<<Modified>>", self._on_note_modified)
        self.note_info = ttk.Label(right, text="Zapis automatyczny.", foreground="#777")
        self.note_info.pack(fill="x")

        self.status = ttk.Label(self.root, text="Gotowy", anchor="w")
        self.status.pack(fill="x", padx=6, pady=(0, 4))
        self.entry.focus()

    def _sync_opts(self):
        config.CONFIRM_ALL_ACTIONS = self.var_supervise.get()

    # ---------- wątki -> UI ----------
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

    # ---------- interfejs dla agenta ----------
    def log(self, text: str, kind: str = "info"):
        prefix = {"user": "Ty: ", "assistant": "Asystent: "}.get(kind, "")

        def do():
            self.chat.configure(state="normal")
            self.chat.insert("end", prefix + text.strip() + "\n\n", kind)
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
            if self.var_hide.get() and self.busy.is_set():
                self.root.iconify()
            return ok

        ok = self._call_ui_and_wait(ask)
        self.log(f"Zgoda: {'TAK' if ok else 'NIE'} - {action}", "info")
        return bool(ok)

    def confirm_actions(self, descriptions: list[str]) -> bool:
        return self.confirm("Wykonam na ekranie:\n" + "\n".join(descriptions), "tryb nadzoru")

    # ---------- akcje użytkownika ----------
    def send(self, text: str | None = None, from_voice: bool = False):
        text = (text if text is not None else self.entry.get()).strip()
        if not text:
            return
        if self.busy.is_set():
            self.log("Poczekaj, aż skończę (albo powiedz „stop” / naciśnij ⏹).", "info")
            return
        self.entry.delete(0, "end")
        self.log(("🗣 " if from_voice else "") + text, "user")
        if self.var_log_conv.get():
            self._log_conv("Ty", text)
        self._start_job(self.agent, text, speak=from_voice and self.conversation, log_reply=True)

    def _start_job(self, agent, text: str, on_done=None, speak: bool = False, log_reply: bool = False):
        self.busy.set()
        self.current_agent = agent
        self.status.configure(text="Pracuję…")
        # w rozmowie głosowej nie chowamy okna - pytanie mogło nie wymagać klikania
        if self.var_hide.get() and agent.computer and not self.conversation:
            self.root.iconify()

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
                if reply and self.speaker and (self.var_speak.get() or speak):
                    self.speaker.say(reply)
                if reply and log_reply and self.var_log_conv.get():
                    self._log_conv("Asystent", reply)
                self._on_ui(self.refresh_notes)
                if on_done:
                    on_done(reply)

        threading.Thread(target=work, daemon=True).start()

    def _job_finished(self):
        self._update_status()
        self.root.deiconify()
        self.root.lift()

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
            self.log("Mikrofon niedostępny (zainstaluj pakiety z requirements.txt).", "error")
            return
        if not self.recorder.recording:
            try:
                self.recorder.start()
            except Exception as e:
                self.log(f"Nie mogę włączyć mikrofonu: {e}", "error")
                return
            self.btn_mic.configure(text="⏺")
            self.status.configure(text="Słucham… (kliknij 🎤 / F9 ponownie, aby zakończyć)")
            return
        audio = self.recorder.stop()
        self.btn_mic.configure(text="🎤")
        self.status.configure(text="Rozpoznaję mowę…")

        def work():
            from .voice import transcribe

            try:
                text = transcribe(audio)
            except Exception as e:
                self.log(f"Błąd rozpoznawania mowy: {e}", "error")
                text = ""
            self._on_ui(lambda: self.status.configure(text="Gotowy"))
            if text:
                self._on_ui(lambda: self.send(text))
            else:
                self.log("Nic nie usłyszałem.", "info")

        threading.Thread(target=work, daemon=True).start()

    def open_notes(self):
        from .tools import open_target

        open_target(str(config.NOTES_DIR))

    # ---------- notatki ----------
    def refresh_notes(self):
        self._notes = notes.list_notes()
        self.notes_list.delete(0, "end")
        for p in self._notes:
            self.notes_list.insert("end", p.stem)
        if self.note_path in self._notes:
            i = self._notes.index(self.note_path)
            self.notes_list.selection_clear(0, "end")
            self.notes_list.selection_set(i)
            if not self.note_text.edit_modified():
                self._reload_note_if_changed()

    def _reload_note_if_changed(self):
        # np. asystent dopisał coś do otwartej notatki przez save_note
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
        self.tabs.select(1)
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
        self.note_title.configure(text="(wybierz albo utwórz notatkę)")
        self._set_note_text("")
        self.refresh_notes()

    def _on_note_modified(self, _event=None):
        if not self.note_text.edit_modified():
            return
        if self.note_path is None:
            # ktoś zaczął pisać bez otwartej notatki - tworzymy ją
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

    # ---------- głos: rozmowa i dyktowanie ----------
    def _ensure_listener(self) -> bool:
        if self.listener and self.listener.is_alive():
            return True
        if not config.VOICE_ENABLED:
            self.log("Głos jest wyłączony w ustawieniach (.env: ASYSTENT_GLOS=1).", "error")
            return False
        try:
            from .voice import ContinuousListener
            import sounddevice  # noqa: F401 - sprawdzamy, czy jest mikrofon/pakiet
        except Exception as e:
            self.log(f"Mikrofon niedostępny: {e}. Uruchom start.bat, żeby doinstalować pakiety głosu.", "error")
            return False
        self.listener = ContinuousListener(
            on_text=lambda t: self._on_ui(lambda: self.handle_speech(t)),
            is_paused=lambda: bool(self.speaker and self.speaker.busy),
            on_state=lambda st: self._on_ui(lambda: self._update_status(st)),
        )
        self.listener.start()
        self.log("Słucham. Pierwsze uruchomienie rozpoznawania mowy może potrwać (pobieranie modelu).", "info")
        return True

    def _stop_listener_if_unused(self):
        if not self.conversation and not self.dictating and self.listener:
            self.listener.stop()
            self.listener = None
            self._update_status()

    def toggle_conversation(self):
        if self.conversation:
            self.conversation = False
            self.btn_conv.configure(text="🗣 Rozmowa: WYŁ", relief="raised", bg=self.root.cget("bg"))
            self._stop_listener_if_unused()
            self.log("Rozmowa głosowa wyłączona.", "info")
            return
        if not self._ensure_listener():
            return
        self.conversation = True
        self.btn_conv.configure(text="🗣 Rozmowa: WŁ", relief="sunken", bg="#c8e6c9")
        self.log("Rozmowa głosowa włączona - mów normalnie, odpowiem na głos.", "info")
        self._update_status()

    def toggle_dictation(self):
        if self.dictating:
            self.dictating = False
            self.btn_dict.configure(text="🎤 Dyktuj", relief="raised", bg=self.root.cget("bg"))
            self.save_note_now()
            self._stop_listener_if_unused()
            self.log("Koniec dyktowania.", "info")
            self._update_status()
            return
        if not self._ensure_listener():
            return
        self.dictating = True
        self._ensure_note()
        self.tabs.select(1)
        self.btn_dict.configure(text="⏺ Dyktuję… (kliknij, aby zakończyć)", relief="sunken", bg="#ffcdd2")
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
        parts = []
        if self.busy.is_set():
            parts.append("Pracuję…")
        if self.dictating:
            parts.append(f"⏺ Dyktowanie do „{self.note_path.stem if self.note_path else ''}”")
        if self.conversation:
            parts.append("🗣 Rozmowa włączona")
        if listener_state == "thinking":
            parts.append("rozpoznaję mowę…")
        elif listener_state == "listening" and (self.conversation or self.dictating):
            parts.append("słucham")
        self.status.configure(text=" · ".join(parts) or "Gotowy")

    def show_tasks(self):
        win = tk.Toplevel(self.root)
        win.title("Zaplanowane zadania")
        win.geometry("620x300")
        lb = tk.Listbox(win, font=("Segoe UI", 9))
        lb.pack(fill="both", expand=True, padx=6, pady=6)

        def refresh():
            lb.delete(0, "end")
            self._tasks = scheduler.load_tasks()
            for t in self._tasks:
                lb.insert("end", scheduler.describe(t))
            if not self._tasks:
                lb.insert("end", "Brak zadań. Powiedz np.: 'Codziennie o 8:00 sprawdź kurs euro i zapisz do notatki'.")

        def delete():
            sel = lb.curselection()
            if sel and sel[0] < len(self._tasks):
                scheduler.delete_task(self._tasks[sel[0]]["id"])
                refresh()

        def run_now():
            sel = lb.curselection()
            if sel and sel[0] < len(self._tasks):
                self._run_scheduled(self._tasks[sel[0]])

        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(btns, text="Uruchom teraz", command=run_now).pack(side="left")
        ttk.Button(btns, text="Usuń", command=delete).pack(side="left", padx=4)
        ttk.Button(btns, text="Odśwież", command=refresh).pack(side="left")
        refresh()

    # ---------- zadania zaplanowane ----------
    def _run_scheduled(self, task: dict):
        if self.busy.is_set():
            self.log(f"Zadanie '{task['title']}' czeka - jestem zajęty.", "info")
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
        if self.listener:
            self.listener.stop()
        self.sched.stop()
        self.root.destroy()
