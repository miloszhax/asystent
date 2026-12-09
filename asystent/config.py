"""Ustawienia wczytywane z pliku .env (lub zmiennych środowiskowych)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv jest opcjonalny
    load_dotenv = None

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ASYSTENT_DATA_DIR", APP_DIR / "dane"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
NOTES_DIR = DATA_DIR / "notatki"
NOTES_DIR.mkdir(exist_ok=True)
LOG_DIR = DATA_DIR / "logi"
LOG_DIR.mkdir(exist_ok=True)
TASKS_FILE = DATA_DIR / "zadania.json"

if load_dotenv:
    load_dotenv(APP_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "tak", "yes", "on")


# Dostawca modelu:
#   ollama - DARMOWY, lokalny model na Twoim komputerze (domyślnie)
#   gemini - darmowy limit Google AI Studio (klucz GEMINI_API_KEY)
#   openai - dowolny serwer zgodny z OpenAI (ASYSTENT_BASE_URL + ASYSTENT_API_KEY)
#   claude - płatne API Anthropic, najlepsza jakość sterowania komputerem
PROVIDER = os.environ.get("ASYSTENT_DOSTAWCA", "ollama").strip().lower()
_DEFAULT_MODELS = {"claude": "claude-opus-5-5", "ollama": "qwen3-vl:8b", "gemini": "gemini-flash-latest", "openai": ""}
MODEL = os.environ.get("ASYSTENT_MODEL") or _DEFAULT_MODELS.get(PROVIDER, "")
BASE_URL = os.environ.get("ASYSTENT_BASE_URL") or {
    "ollama": "http://localhost:11434/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}.get(PROVIDER, "")
API_KEY = (os.environ.get("ASYSTENT_API_KEY") or
           (os.environ.get("GEMINI_API_KEY") if PROVIDER == "gemini" else None) or "ollama")
# Ollama: ile tokenów kontekstu (domyślnie Ollama daje tylko 4096, za mało na zrzut ekranu)
OLLAMA_CONTEXT = int(os.environ.get("ASYSTENT_KONTEKST", "16384"))
# Numerowane ramki wokół przycisków na zrzucie (pomaga słabszym modelom trafiać)
UI_MARKS = _bool("ASYSTENT_NUMERUJ_ELEMENTY", True)
# Poziom wysiłku: low / medium / high / xhigh / max
EFFORT = os.environ.get("ASYSTENT_EFFORT", "medium")
MAX_TOKENS = int(os.environ.get("ASYSTENT_MAX_TOKENS", "16000"))
# Maksymalna liczba kroków (zapytań do modelu) w jednym poleceniu
MAX_STEPS = int(os.environ.get("ASYSTENT_MAX_STEPS", "60"))

# Zrzuty ekranu są zmniejszane do tego rozmiaru (1080p to dobry kompromis koszt/jakość)
SCREEN_MAX_W = int(os.environ.get("ASYSTENT_SCREEN_MAX_W", "1920"))
SCREEN_MAX_H = int(os.environ.get("ASYSTENT_SCREEN_MAX_H", "1080"))

# Bezpieczeństwo
# True = pytaj o zgodę przed KAŻDĄ akcją myszy/klawiatury (tryb nadzoru)
CONFIRM_ALL_ACTIONS = _bool("ASYSTENT_POTWIERDZAJ_WSZYSTKO", False)
# Czy wolno sterować komputerem (myszą i klawiaturą)
ALLOW_COMPUTER = _bool("ASYSTENT_STEROWANIE_KOMPUTEREM", True)

# Głos
VOICE_ENABLED = _bool("ASYSTENT_GLOS", True)
SPEAK_REPLIES = _bool("ASYSTENT_CZYTAJ_ODPOWIEDZI", False)
WHISPER_MODEL = os.environ.get("ASYSTENT_WHISPER_MODEL", "small")
LANGUAGE = os.environ.get("ASYSTENT_JEZYK", "pl")
# Rozpoznawanie mowy: cpu (pewne) albo cuda/auto (karta graficzna NVIDIA - wymaga bibliotek CUDA i cuDNN)
WHISPER_DEVICE = os.environ.get("ASYSTENT_WHISPER_URZADZENIE", "cpu").strip().lower() or "cpu"
# Wczytaj model AI do pamięci zaraz po starcie, żeby pierwsze polecenie było szybsze
WARM_UP = _bool("ASYSTENT_ROZGRZEWKA", True)
# Silnik rozpoznawania mowy: auto (Whisper, a gdy nie działa - Vosk), whisper albo vosk
STT_ENGINE = os.environ.get("ASYSTENT_ROZPOZNAWANIE", "auto").strip().lower() or "auto"
