"""Zadania zaplanowane: zapis w dane/zadania.json i wątek, który je uruchamia.

Rodzaje harmonogramu:
  once     - jednorazowo: date (RRRR-MM-DD) + time (GG:MM)
  daily    - codziennie o time (GG:MM), opcjonalnie tylko w weekdays (0=pon ... 6=niedz)
  interval - co `minutes` minut
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Callable

from . import config

_lock = threading.RLock()
WEEKDAYS_PL = ["pon", "wt", "śr", "czw", "pt", "sob", "niedz"]


def load_tasks() -> list[dict]:
    with _lock:
        if not config.TASKS_FILE.exists():
            return []
        try:
            return json.loads(config.TASKS_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []


def save_tasks(tasks: list[dict]) -> None:
    with _lock:
        tmp = config.TASKS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(config.TASKS_FILE)


def _parse_hm(s: str) -> tuple[int, int]:
    h, m = s.strip().split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("Nieprawidłowa godzina")
    return h, m


def compute_next_run(task: dict, now: datetime | None = None) -> str | None:
    now = now or datetime.now()
    kind = task["kind"]
    if kind == "once":
        h, m = _parse_hm(task["time"])
        d = datetime.strptime(task["date"], "%Y-%m-%d").replace(hour=h, minute=m)
        return d.isoformat(timespec="minutes") if d > now and not task.get("last_run") else None
    if kind == "daily":
        h, m = _parse_hm(task["time"])
        days = task.get("weekdays") or list(range(7))
        cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand <= now:
            cand += timedelta(days=1)
        for _ in range(8):
            if cand.weekday() in days:
                return cand.isoformat(timespec="minutes")
            cand += timedelta(days=1)
        return None
    if kind == "interval":
        minutes = max(1, int(task["minutes"]))
        return (now + timedelta(minutes=minutes)).isoformat(timespec="minutes")
    raise ValueError(f"Nieznany rodzaj harmonogramu: {kind}")


def add_task(prompt: str, kind: str, time_str: str | None = None, date: str | None = None,
             minutes: int | None = None, weekdays: list[int] | None = None,
             allow_risky: bool = False, title: str | None = None) -> dict:
    task = {
        "id": uuid.uuid4().hex[:8],
        "title": title or prompt[:60],
        "prompt": prompt,
        "kind": kind,
        "time": time_str,
        "date": date,
        "minutes": minutes,
        "weekdays": weekdays,
        "allow_risky": allow_risky,
        "enabled": True,
        "last_run": None,
        "created": datetime.now().isoformat(timespec="minutes"),
    }
    task["next_run"] = compute_next_run(task)
    if task["next_run"] is None:
        raise ValueError("Ten termin już minął albo harmonogram jest pusty")
    with _lock:
        tasks = load_tasks()
        tasks.append(task)
        save_tasks(tasks)
    return task


def delete_task(task_id: str) -> bool:
    with _lock:
        tasks = load_tasks()
        new = [t for t in tasks if t["id"] != task_id]
        save_tasks(new)
        return len(new) != len(tasks)


def describe(task: dict) -> str:
    if task["kind"] == "once":
        when = f"jednorazowo {task['date']} {task['time']}"
    elif task["kind"] == "daily":
        days = task.get("weekdays")
        when = f"codziennie o {task['time']}" + (
            f" ({', '.join(WEEKDAYS_PL[d] for d in days)})" if days and len(days) < 7 else "")
    else:
        when = f"co {task['minutes']} min"
    state = "" if task.get("enabled", True) else " [wyłączone]"
    return f"[{task['id']}] {task['title']} | {when} | następne: {task.get('next_run') or '-'}{state}"


class Scheduler(threading.Thread):
    """Co 20 sekund sprawdza, czy jakieś zadanie powinno się uruchomić."""

    def __init__(self, run_task: Callable[[dict], None], is_busy: Callable[[], bool]):
        super().__init__(daemon=True, name="scheduler")
        self.run_task = run_task
        self.is_busy = is_busy
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.wait(20):
            try:
                self.tick()
            except Exception as e:  # nie zabijamy wątku przez jeden błąd
                print("Błąd harmonogramu:", e)

    def tick(self, now: datetime | None = None):
        now = now or datetime.now()
        if self.is_busy():
            return  # asystent coś robi - zadanie poczeka do następnego sprawdzenia
        due = None
        with _lock:
            tasks = load_tasks()
            for t in tasks:
                if t.get("enabled", True) and t.get("next_run") and datetime.fromisoformat(t["next_run"]) <= now:
                    due = t
                    t["last_run"] = now.isoformat(timespec="minutes")
                    t["next_run"] = compute_next_run(t, now)
                    if t["next_run"] is None:
                        t["enabled"] = False
                    break
            if due:
                save_tasks(tasks)
        if due:
            self.run_task(due)
