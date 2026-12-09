"""Notatki (pliki w dane/notatki) i rozpoznawanie poleceń głosowych dotyczących notatek."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config

NOTE_EXT = {".md", ".txt", ".csv"}


def list_notes() -> list[Path]:
    files = [p for p in config.NOTES_DIR.iterdir() if p.is_file() and p.suffix.lower() in NOTE_EXT]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name.strip()) or "notatka"
    if Path(name).suffix.lower() not in NOTE_EXT:
        name += ".md"
    return name


def new_note(title: str | None = None) -> Path:
    base = safe_name(title or f"notatka {datetime.now():%Y-%m-%d %H%M}")
    path = config.NOTES_DIR / base
    i = 2
    while path.exists():
        path = config.NOTES_DIR / f"{Path(base).stem} ({i}){Path(base).suffix}"
        i += 1
    path.write_text("", encoding="utf-8")
    return path


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def append(path: Path, text: str) -> None:
    old = read(path)
    sep = "" if not old or old.endswith(("\n", " ")) else " "
    write(path, old + sep + text)


def conversation_log_path() -> Path:
    return config.NOTES_DIR / f"rozmowa {datetime.now():%Y-%m-%d}.md"


def log_conversation(who: str, text: str) -> Path:
    path = conversation_log_path()
    line = f"**{datetime.now():%H:%M} {who}:** {text.strip()}\n\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
    return path


# ---------- polecenia głosowe ----------
def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c)).replace("ł", "l")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


STOP_WORDS = {"stop", "przestan", "zatrzymaj sie", "zatrzymaj", "stoj", "cisza", "anuluj"}
DICTATION_START = ("zacznij dyktowanie", "wlacz dyktowanie", "dyktowanie", "dyktuj", "tryb dyktowania")
DICTATION_END = ("koniec dyktowania", "zakoncz dyktowanie", "wylacz dyktowanie", "stop dyktowanie",
                 "koniec notatki")
NOTE_PREFIXES = ("zapisz w notatce", "zapisz do notatki", "dopisz do notatki", "zapisz notatke", "zanotuj",
                 "notatka", "notuj")
NEW_NOTE = ("nowa notatka", "utworz notatke", "zaloz notatke", "stworz notatke")


def route(text: str, dictating: bool) -> tuple[str, str]:
    """Decyduje, co zrobić z wypowiedzią. Zwraca (akcja, tekst):
    stop | dictation_on | dictation_off | new_note | note (dopisz tekst) | ask (pytanie do asystenta)."""
    n = _norm(text)
    if n in STOP_WORDS:
        return "stop", ""
    if any(n == p or n.startswith(p + " ") for p in DICTATION_END):
        return "dictation_off", ""
    if dictating:
        return "note", text.strip()
    if n in DICTATION_START:
        return "dictation_on", ""
    for p in NEW_NOTE:
        if n == p or n.startswith(p + " "):
            return "new_note", _strip_words(text, len(p.split()))
    for p in NOTE_PREFIXES:
        if n.startswith(p + " "):
            return "note", _strip_words(text, len(p.split()))
    return "ask", text.strip()


def _strip_words(text: str, count: int) -> str:
    """Usuwa pierwsze `count` słów (polecenie) i zostawia treść, z oryginalnymi polskimi znakami."""
    words = text.strip().split()
    rest = " ".join(words[count:]).lstrip(" :,.-")
    return rest[:1].upper() + rest[1:] if rest else ""
