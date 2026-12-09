"""Pomiar czasu startu: każdy etap dopisuje jedną linię do dane/logi/czasy_startu.txt.

Tylko biblioteka standardowa - używane też przez aktualizuj.py i przygotuj.py.
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "dane" / "logi" / "czasy_startu.txt"
T0_FILE = ROOT / "dane" / ".start_t0"  # chwila uruchomienia start.bat (zapisuje aktualizuj.py)
MAX_LINES = 300


def mark_start() -> None:
    try:
        T0_FILE.parent.mkdir(parents=True, exist_ok=True)
        T0_FILE.write_text(str(time.time()))
    except OSError:
        pass


def since_start() -> float | None:
    try:
        t = time.time() - float(T0_FILE.read_text().strip())
        return t if 0 <= t < 3600 else None
    except (OSError, ValueError):
        return None


class Stoper:
    def __init__(self, who: str):
        self.who = who
        self.t0 = self.t = time.perf_counter()
        self.parts: list[tuple[str, float]] = []

    def krok(self, name: str) -> None:
        now = time.perf_counter()
        self.parts.append((name, now - self.t))
        self.t = now

    def zapisz(self, extra: str = "") -> None:
        total = time.perf_counter() - self.t0
        parts = ", ".join(f"{n} {s:.1f}s" for n, s in self.parts)
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {self.who}: {parts}{', ' if parts else ''}razem {total:.1f}s"
        if extra:
            line += f" | {extra}"
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
            lines = (lines + [line])[-MAX_LINES:]
            LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass
