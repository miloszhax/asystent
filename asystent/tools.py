"""Własne narzędzia asystenta (poza sterowaniem ekranem i wyszukiwaniem w sieci)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import webbrowser
from datetime import datetime

from . import config, scheduler

CUSTOM_TOOLS = [
    {
        "name": "request_confirmation",
        "description": (
            "Zapytaj użytkownika o zgodę ZANIM wykonasz akcję, której nie da się łatwo cofnąć "
            "albo która wychodzi na zewnątrz: wysłanie wiadomości/maila, zakup lub płatność, "
            "usunięcie plików, zmiana ustawień systemu, instalacja programów, logowanie, "
            "publikowanie czegokolwiek. Zwraca 'TAK' albo 'NIE'. Przy 'NIE' nie wykonuj tej akcji."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "Co dokładnie chcesz zrobić, konkretnie (np. 'Wyślę maila do jan@x.pl z tematem ...')."},
                "reason": {"type": "string", "description": "Dlaczego to jest potrzebne do wykonania polecenia."},
            },
            "required": ["action", "reason"],
        },
    },
    {
        "name": "open_target",
        "description": (
            "Otwórz program, plik, folder albo adres URL tak, jakby użytkownik kliknął go dwukrotnie "
            "(np. 'notepad', 'calc', 'https://allegro.pl', 'C:\\\\Users\\\\Kamil\\\\Documents'). "
            "Szybsze i pewniejsze niż szukanie ikony na ekranie. Po otwarciu zrób zrzut ekranu."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"target": {"type": "string"}},
            "required": ["target"],
        },
    },
    {
        "name": "save_note",
        "description": (
            "Zapisz wynik (np. zebrane dane, zestawienie, raport) do pliku tekstowego/Markdown/CSV "
            "w folderze notatek asystenta. Używaj zwłaszcza w zadaniach zaplanowanych, żeby użytkownik "
            "znalazł wynik po powrocie. Zwraca pełną ścieżkę pliku."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Nazwa pliku, np. 'ceny-laptopow.md' albo 'kursy.csv'."},
                "content": {"type": "string"},
                "append": {"type": "boolean", "description": "true = dopisz na końcu istniejącego pliku."},
            },
            "required": ["filename", "content"],
        },
    },
    {
        "name": "read_note",
        "description": (
            "Przeczytaj notatkę użytkownika z folderu notatek (także te, które sam pisze lub dyktuje). "
            "Bez filename zwraca listę notatek."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"filename": {"type": "string"}},
        },
    },
    {
        "name": "schedule_task",
        "description": (
            "Zaplanuj zadanie, które asystent wykona sam w przyszłości (gdy aplikacja jest uruchomiona). "
            "prompt to pełne, samodzielne polecenie (zadanie uruchomi się bez historii tej rozmowy). "
            "kind: 'once' (wymaga date i time), 'daily' (wymaga time, opcjonalnie weekdays 0=pon..6=niedz), "
            "'interval' (wymaga minutes). allow_risky=true pozwala w tym zadaniu na akcje wymagające zgody "
            "- ustaw tylko, jeśli użytkownik wprost tego chciał."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "prompt": {"type": "string"},
                "kind": {"type": "string", "enum": ["once", "daily", "interval"]},
                "time": {"type": "string", "description": "GG:MM, czas lokalny"},
                "date": {"type": "string", "description": "RRRR-MM-DD"},
                "minutes": {"type": "integer", "minimum": 1},
                "weekdays": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 6}},
                "allow_risky": {"type": "boolean"},
            },
            "required": ["title", "prompt", "kind"],
        },
    },
    {
        "name": "list_tasks",
        "description": "Pokaż listę zaplanowanych zadań.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "delete_task",
        "description": "Usuń zaplanowane zadanie po jego id (id z list_tasks).",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
]


def _safe_filename(name: str) -> str:
    name = os.path.basename(name.strip()) or "notatka.md"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    if "." not in name:
        name += ".md"
    return name


def open_target(target: str) -> str:
    t = target.strip()
    if re.match(r"^https?://", t, re.I):
        webbrowser.open(t)
        return f"Otwarto w przeglądarce: {t}"
    if sys.platform == "win32":
        try:
            os.startfile(t)  # type: ignore[attr-defined]
            return f"Otwarto: {t}"
        except OSError:
            # np. 'notepad' albo 'calc' - uruchom przez polecenie start
            subprocess.Popen(["cmd", "/c", "start", "", t], shell=False)
            return f"Uruchomiono: {t}"
    subprocess.Popen(["xdg-open", t])
    return f"Otwarto: {t}"


def save_note(filename: str, content: str, append: bool = False) -> str:
    path = config.NOTES_DIR / _safe_filename(filename)
    mode = "a" if append else "w"
    with open(path, mode, encoding="utf-8") as f:
        if append and path.exists() and path.stat().st_size:
            f.write("\n")
        f.write(content)
    return f"Zapisano: {path}"


def run_custom_tool(name: str, inp: dict, confirm) -> tuple[str, bool]:
    """Wykonuje własne narzędzie. Zwraca (treść wyniku, czy_błąd)."""
    if name == "request_confirmation":
        ok = confirm(inp.get("action", ""), inp.get("reason", ""))
        return ("TAK" if ok else "NIE - użytkownik nie zgodził się (albo jest nieobecny). Nie wykonuj tej akcji."), False
    if name == "open_target":
        return open_target(inp["target"]), False
    if name == "save_note":
        return save_note(inp["filename"], inp["content"], bool(inp.get("append"))), False
    if name == "read_note":
        fn = (inp.get("filename") or "").strip()
        files = sorted(p.name for p in config.NOTES_DIR.iterdir() if p.is_file())
        if not fn:
            return ("Notatki:\n" + "\n".join(files)) if files else "Brak notatek.", False
        path = config.NOTES_DIR / _safe_filename(fn)
        if not path.exists():
            match = [f for f in files if fn.lower() in f.lower()]
            if not match:
                return f"Nie ma notatki '{fn}'. Dostępne: {', '.join(files) or 'brak'}", True
            path = config.NOTES_DIR / match[0]
        text = path.read_text(encoding="utf-8", errors="replace")
        return f"{path.name}:\n{text[:8000]}" + ("\n[...ucięto]" if len(text) > 8000 else ""), False
    if name == "schedule_task":
        try:
            t = scheduler.add_task(
                prompt=inp["prompt"], kind=inp["kind"], time_str=inp.get("time"), date=inp.get("date"),
                minutes=inp.get("minutes"), weekdays=inp.get("weekdays"),
                allow_risky=bool(inp.get("allow_risky")), title=inp.get("title"),
            )
        except (KeyError, ValueError) as e:
            return f"Nie udało się zaplanować: {e}", True
        return "Zaplanowano: " + scheduler.describe(t), False
    if name == "list_tasks":
        tasks = scheduler.load_tasks()
        return ("\n".join(scheduler.describe(t) for t in tasks) or "Brak zaplanowanych zadań."), False
    if name == "delete_task":
        ok = scheduler.delete_task(inp["task_id"])
        return ("Usunięto." if ok else "Nie ma zadania o takim id."), not ok
    return f"Nieznane narzędzie: {name}", True


def now_str() -> str:
    days = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
    n = datetime.now()
    return f"{days[n.weekday()]}, {n.strftime('%Y-%m-%d %H:%M')}"
