"""Ollama: model z większym kontekstem.

Domyślnie Ollama daje modelom tylko 4096 tokenów kontekstu, a zrzut ekranu + opis narzędzi
zajmuje więcej. Przez interfejs zgodny z OpenAI nie da się tego zmienić w zapytaniu, więc
tworzymy w Ollamie kopię modelu z ustawionym num_ctx (np. "asystent-qwen3-vl-8b").
Tylko biblioteka standardowa - używane też przez przygotuj.py.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _req(path: str, body: dict | None = None, timeout: float = 10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA_URL + path, data=data, headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def ctx_model_name(base: str, num_ctx: int) -> str:
    return "asystent-" + re.sub(r"[^a-z0-9._-]+", "-", base.lower()) + f"-{num_ctx // 1024}k"


def installed_models() -> set[str]:
    return {m.get("name") for m in _req("/api/tags").get("models", [])}


def ensure_ctx_model(base: str, num_ctx: int) -> str:
    """Zwraca nazwę modelu z dużym kontekstem (tworzy go, jeśli trzeba). Przy błędzie zwraca `base`."""
    if num_ctx <= 4096:
        return base
    name = ctx_model_name(base, num_ctx)
    try:
        if name + ":latest" in installed_models() or name in installed_models():
            return name
        try:  # nowsze Ollamy
            _req("/api/create", {"model": name, "from": base, "parameters": {"num_ctx": num_ctx}, "stream": False},
                 timeout=300)
        except Exception:  # starsze Ollamy - przez Modelfile
            _req("/api/create", {"name": name, "modelfile": f"FROM {base}\nPARAMETER num_ctx {num_ctx}",
                                 "stream": False}, timeout=300)
        return name
    except Exception:
        return base


def is_up() -> bool:
    try:
        _req("/api/version", timeout=2)
        return True
    except Exception:
        return False


def wait_until_up(seconds: float = 90) -> bool:
    """Czeka, aż Ollama zacznie odpowiadać (start.bat uruchamia ją w tle, bez czekania)."""
    import time

    end = time.monotonic() + seconds
    while True:
        if is_up():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(1)


def warm_up(model: str) -> bool:
    """Wczytuje model do pamięci zawczasu, żeby pierwsze polecenie nie czekało na to (pusty prompt = tylko wczytaj)."""
    try:
        _req("/api/generate", {"model": model, "keep_alive": "30m", "stream": False}, timeout=600)
        return True
    except Exception:
        return False
