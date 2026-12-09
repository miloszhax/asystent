"""Przygotowanie przed startem: pakiety, plik .env, Ollama i model AI.

Uruchamiany przez start.bat interpreterem z .venv. Używa tylko biblioteki standardowej,
żeby działał nawet wtedy, gdy żaden pakiet nie jest jeszcze zainstalowany.
Kod wyjścia 0 = wszystko gotowe, 1 = problem (opis jest wypisany na ekranie).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
OLLAMA_URL = "http://127.0.0.1:11434"
# połączenia do Ollamy zawsze bez serwera proxy (to lokalny program)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# Zapis udanego przygotowania. Dopóki nic się nie zmieni (wersja programu, Python, ustawienia modelu),
# kolejne starty pomijają instalowanie pakietów i sprawdzanie modelu - to one trwały najdłużej.
STAMP = ROOT / "dane" / ".przygotowanie.json"
RECHECK_DAYS = 7

# (nazwa do importu, pakiet do instalacji)
CORE = [("dotenv", "python-dotenv"), ("pyautogui", "pyautogui"), ("mss", "mss"), ("PIL", "Pillow"),
        ("pyperclip", "pyperclip"), ("httpx", "httpx")]
EXTRA = [("ddgs", "ddgs"), ("bs4", "beautifulsoup4"), ("sv_ttk", "sv-ttk")]
if sys.platform == "win32":
    EXTRA.append(("uiautomation", "uiautomation"))
VOICE = [("sounddevice", "sounddevice"), ("numpy", "numpy"), ("faster_whisper", "faster-whisper"),
         ("pyttsx3", "pyttsx3")]
PROVIDER_PKG = {"claude": [("anthropic", "anthropic")]}
OPENAI_PKG = [("openai", "openai")]


def say(msg: str = "") -> None:
    print(msg, flush=True)


def read_env() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def missing(pkgs):
    return [(mod, pkg) for mod, pkg in pkgs if importlib.util.find_spec(mod) is None]


def pip_install(pkg: str) -> bool:
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary",
                        pkg])
    importlib.invalidate_caches()
    return r.returncode == 0


FAILED_OPTIONAL: list[str] = []


def ensure_packages(group, name: str, required: bool) -> bool:
    todo = missing(group)
    if not todo:
        return True
    say(f"Instaluję: {', '.join(p for _, p in todo)} ({name})...")
    failed = [pkg for _, pkg in todo if not pip_install(pkg)]
    if not required:
        FAILED_OPTIONAL.extend(failed)
    if not failed:
        return True
    if required:
        say()
        say(f"BŁĄD: nie udało się zainstalować: {', '.join(failed)}.")
        say("Sprawdź połączenie z internetem i uruchom start.bat ponownie.")
        say(f"Jeśli to się powtarza, zainstaluj Pythona 3.12 z python.org (masz {sys.version.split()[0]}),")
        say("usuń folder .venv i uruchom start.bat jeszcze raz.")
        return False
    say(f"Uwaga: nie udało się zainstalować {', '.join(failed)} - {name} nie będzie działać, reszta tak.")
    return True


# ---------------- Ollama ----------------
def ollama_get(path: str, timeout: float = 3):
    with _OPENER.open(OLLAMA_URL + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ollama_running() -> bool:
    try:
        ollama_get("/api/version")
        return True
    except Exception:
        return False


def find_ollama_exe() -> str | None:
    exe = shutil.which("ollama")
    if exe:
        return exe
    candidates = []
    for var in ("OLLAMA_EXE",):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]))
    env_path = read_env().get("OLLAMA_EXE")
    if env_path:
        candidates.append(Path(env_path))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            candidates.append(Path(pf) / "Ollama" / "ollama.exe")
    if sys.platform == "win32":
        for d in string.ascii_uppercase:
            root = Path(f"{d}:\\")
            if root.exists():
                candidates += [root / "Ollama" / "ollama.exe", root / "Programs" / "Ollama" / "ollama.exe",
                               root / "Program Files" / "Ollama" / "ollama.exe"]
    for c in candidates:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            continue
    return None


def start_ollama(wait: bool = True) -> bool:
    exe = find_ollama_exe()
    if not exe:
        say()
        say("BŁĄD: nie znalazłem programu Ollama.")
        say("1) Zainstaluj go ze strony https://ollama.com/download")
        say("2) Jeśli jest już zainstalowany w nietypowym miejscu, dopisz do pliku .env linię, np.:")
        say("   OLLAMA_EXE=E:\\Ollama\\ollama.exe")
        return False
    say(f"Uruchamiam Ollamę ({exe})...")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
    subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    if not wait:  # asystent sam poczeka na Ollamę w tle - okno pokaże się od razu
        return True
    for _ in range(30):
        time.sleep(1)
        if ollama_running():
            return True
    say("BŁĄD: Ollama nie odpowiada. Uruchom ją ręcznie (ikona Ollama w menu Start) i spróbuj ponownie.")
    return False


def ensure_model(model: str) -> bool:
    try:
        names = {m.get("name") for m in ollama_get("/api/tags").get("models", [])}
    except Exception as e:
        say(f"BŁĄD: nie mogę odczytać listy modeli z Ollamy: {e}")
        return False
    want = model if ":" in model else model + ":latest"
    if want in names:
        return True
    say(f"Pobieram model AI {model} - za pierwszym razem to kilka GB, może potrwać dłuższą chwilę...")
    req = urllib.request.Request(OLLAMA_URL + "/api/pull", data=json.dumps({"model": model}).encode(),
                                 headers={"Content-Type": "application/json"})
    last = ""
    try:
        with _OPENER.open(req, timeout=600) as r:
            for raw in r:
                try:
                    ev = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if ev.get("error"):
                    say(f"\nBŁĄD Ollamy: {ev['error']}")
                    return False
                status = ev.get("status", "")
                if ev.get("total"):
                    pct = int(100 * ev.get("completed", 0) / ev["total"])
                    line = f"  {status[:30]} {pct}%"
                else:
                    line = f"  {status}"
                if line != last:
                    print("\r" + line.ljust(60), end="", flush=True)
                    last = line
    except urllib.error.URLError as e:
        say(f"\nBŁĄD pobierania modelu: {e}")
        return False
    say("\nModel gotowy.")
    return True


def ensure_icon() -> Path | None:
    ico = ROOT / "asystent.ico"
    if ico.exists():
        return ico
    try:
        from ikona import make_icon

        return make_icon(ico)
    except Exception as e:
        say(f"Uwaga: nie udało się utworzyć ikony ({e}).")
        return None


def ensure_desktop_shortcut(icon: Path | None) -> None:
    """Tworzy skrót "Asystent" na pulpicie (raz; jeśli go usuniesz, nie wróci).
    Pulpit odczytujemy z Windows, więc działa też, gdy jest w OneDrive."""
    if sys.platform != "win32":
        return
    marker = ROOT / "dane" / ".skrot_na_pulpicie"
    if marker.exists():
        return
    def q(p) -> str:  # ścieżka w apostrofach PowerShella
        return "'" + str(p).replace("'", "''") + "'"

    target = ROOT / "start.bat"
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Asystent.lnk'));"
        f"$s.TargetPath={q(target)};"
        f"$s.WorkingDirectory={q(ROOT)};"
        "$s.WindowStyle=7;"
        "$s.Description='Asystent AI';"
        + (f"$s.IconLocation={q(str(icon) + ',0')};" if icon else "")
        + "$s.Save();Write-Output (Join-Path $d 'Asystent.lnk')"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", ps], capture_output=True, text=True, timeout=30)
    except Exception as e:
        say(f"Uwaga: nie udało się utworzyć skrótu na pulpicie ({e}).")
        return
    if r.returncode == 0:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(r.stdout.strip(), encoding="utf-8")
        say(f"Utworzono skrót na pulpicie: {r.stdout.strip()}")
    else:
        say(f"Uwaga: nie udało się utworzyć skrótu na pulpicie: {r.stderr.strip()[:200]}")


def fingerprint(env: dict) -> str:
    """Wszystko, od czego zależy wynik przygotowania. Zmiana = pełne sprawdzenie przy następnym starcie."""
    h = hashlib.sha256()
    for f in ("przygotuj.py", "requirements.txt"):
        try:
            h.update((ROOT / f).read_bytes())
        except OSError:
            pass
    h.update(sys.version.encode())
    h.update(sys.executable.encode())
    for k in ("ASYSTENT_DOSTAWCA", "ASYSTENT_MODEL", "ASYSTENT_KONTEKST", "ASYSTENT_GLOS"):
        h.update(f"{k}={env.get(k, '')}".encode())
    return h.hexdigest()


def read_stamp() -> dict:
    try:
        return json.loads(STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_stamp(fp: str) -> None:
    try:
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.write_text(json.dumps({"fp": fp, "t": time.time(), "nieudane": FAILED_OPTIONAL}), encoding="utf-8")
    except OSError:
        pass


def quick_start(env: dict, provider: str) -> bool:
    """Szybka ścieżka: wszystko było już przygotowane. Zwraca False, jeśli trzeba pełnego sprawdzenia."""
    stamp = read_stamp()
    if stamp.get("fp") != fingerprint(env) or time.time() - stamp.get("t", 0) > RECHECK_DAYS * 86400:
        return False
    pkgs = CORE + PROVIDER_PKG.get(provider, OPENAI_PKG)
    if missing(pkgs):
        return False
    if provider == "ollama" and not ollama_running():
        if not start_ollama(wait=False):
            return False
    return True


def main() -> int:
    from asystent.czasy import Stoper

    stoper = Stoper("przygotowanie")
    code = _main(stoper)
    stoper.zapisz("" if code == 0 else f"kod {code}")
    return code


def _main(stoper) -> int:
    say(f"Python {sys.version.split()[0]} ({sys.executable})")
    if sys.version_info < (3, 10):
        say("BŁĄD: potrzebny Python 3.10 lub nowszy. Zainstaluj Pythona 3.12 z python.org.")
        return 1

    if not (ROOT / ".env").exists() and (ROOT / ".env.example").exists():
        shutil.copy(ROOT / ".env.example", ROOT / ".env")
        say("Utworzono plik ustawień .env (domyślnie: darmowy model przez Ollamę).")
    env = read_env()
    provider = (env.get("ASYSTENT_DOSTAWCA") or "ollama").lower()

    if quick_start(env, provider):
        stoper.krok("szybki start")
        say("Wszystko gotowe (sprawdzone wcześniej).")
        return 0

    if importlib.util.find_spec("tkinter") is None:
        say("BŁĄD: ten Python nie ma modułu okienek (tkinter).")
        say("Zainstaluj ponownie Pythona z python.org i zostaw zaznaczone 'tcl/tk and IDLE',")
        say("potem usuń folder .venv i uruchom start.bat jeszcze raz.")
        return 1

    if not ensure_packages(CORE, "podstawowe", required=True):
        return 1
    pkgs = PROVIDER_PKG.get(provider, OPENAI_PKG)
    if not ensure_packages(pkgs, f"model {provider}", required=True):
        return 1
    ensure_packages(EXTRA, "wyszukiwanie i numerowanie przycisków", required=False)
    if env.get("ASYSTENT_GLOS", "1") not in ("0", "false", "nie"):
        ensure_packages(VOICE, "obsługa głosu", required=False)
    stoper.krok("pakiety")

    if provider == "ollama":
        if not ollama_running() and not start_ollama():
            return 1
        stoper.krok("start Ollamy")
        model = env.get("ASYSTENT_MODEL") or "qwen3-vl:8b"
        if not ensure_model(model):
            return 1
        try:
            from asystent.ollama_util import ensure_ctx_model

            ctx = int(env.get("ASYSTENT_KONTEKST") or 16384)
            name = ensure_ctx_model(model, ctx)
            if name != model:
                say(f"Model z większą pamięcią rozmowy gotowy ({ctx} tokenów).")
        except Exception as e:
            say(f"Uwaga: nie udało się ustawić większego kontekstu ({e}).")
        stoper.krok("model")
    elif provider == "gemini" and not env.get("GEMINI_API_KEY"):
        say("BŁĄD: wybrano Gemini, ale w pliku .env brakuje GEMINI_API_KEY.")
        return 1
    elif provider == "claude" and not (env.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")):
        say("BŁĄD: wybrano Claude, ale w pliku .env brakuje ANTHROPIC_API_KEY.")
        return 1
    ensure_desktop_shortcut(ensure_icon())
    stoper.krok("skrót")
    write_stamp(fingerprint(env))
    say("Wszystko gotowe.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(1)
