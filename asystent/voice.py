"""Głos: nagrywanie z mikrofonu, rozpoznawanie mowy (lokalnie, faster-whisper) i czytanie odpowiedzi.

Rozpoznawanie mowy działa w całości na komputerze (bez wysyłania nagrań do chmury).
Model Whisper pobiera się automatycznie przy pierwszym użyciu (~500 MB dla 'small').
"""
from __future__ import annotations

import queue
import re
import threading
import time
from pathlib import Path

from . import config

SAMPLE_RATE = 16000


class Recorder:
    """Nagrywanie w trybie: start() ... stop() -> numpy array (float32, 16 kHz, mono)."""

    def __init__(self, device=None):
        self.gain = 1.0
        self._chunks: list = []
        self._stream = None
        self.device = device
        self._rate = SAMPLE_RATE

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self):
        import sounddevice as sd

        self._chunks = []

        def cb(indata, frames, time_info, status):
            self._chunks.append(indata.copy())

        self._stream, self._rate = open_input(cb, self.device)
        self._stream.start()

    def stop(self):
        import numpy as np

        if not self._stream:
            return None
        self._stream.stop()
        self._stream.close()
        self._stream = None
        if not self._chunks:
            return None
        return apply_gain(resample(np.concatenate(self._chunks, axis=0).flatten(), self._rate), self.gain)


# ---------------- mikrofon ----------------
MIC_HELP = ("Sprawdź w Windows: Ustawienia → Prywatność i zabezpieczenia → Mikrofon → włącz „Dostęp do mikrofonu” "
            "i „Zezwalaj aplikacjom klasycznym na dostęp do mikrofonu”. Możesz też wybrać inny mikrofon "
            "w Ustawieniach asystenta.")


def list_microphones() -> list[tuple[int, str]]:
    """Mikrofony (numer, nazwa) z domyślnego systemu dźwięku Windows - bez powtórzeń z innych sterowników."""
    import sounddevice as sd

    try:
        api = sd.default.hostapi
    except Exception:
        api = None
    out, seen = [], set()
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_input_channels", 0) <= 0:
            continue
        if api is not None and api >= 0 and d.get("hostapi") != api:
            continue
        name = d.get("name", f"mikrofon {i}")
        if name in seen:
            continue
        seen.add(name)
        out.append((i, name))
    return out


def find_microphone(name: str | None):
    """Numer urządzenia po nazwie zapisanej w ustawieniach (None = domyślny Windows)."""
    if not name:
        return None
    try:
        for i, n in list_microphones():
            if n == name:
                return i
    except Exception:
        pass
    return None


def open_input(callback, device=None, blocksize: int = 0):
    """Otwiera mikrofon. Najpierw 16 kHz; jeśli urządzenie tego nie obsługuje - jego własna częstotliwość
    (dźwięk przeliczamy potem na 16 kHz). Zwraca (strumień, częstotliwość)."""
    import sounddevice as sd

    try:
        bs = blocksize
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=bs,
                              device=device, callback=callback), SAMPLE_RATE
    except Exception:
        info = sd.query_devices(device if device is not None else sd.default.device[0], "input")
        rate = int(info["default_samplerate"])
        bs = int(blocksize * rate / SAMPLE_RATE) if blocksize else 0
        return sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=bs,
                              device=device, callback=callback), rate


def level(rms: float) -> float:
    """Głośność 0..1 w skali decybeli (jak w Windows) - cichy mikrofon też rusza paskiem."""
    import math

    if rms <= 0:
        return 0.0
    return max(0.0, min(1.0, (20 * math.log10(rms) + 60) / 54))


def apply_gain(audio, gain: float):
    if audio is None or gain == 1.0:
        return audio
    import numpy as np

    return np.clip(audio * gain, -1.0, 1.0).astype("float32")


def normalize(audio):
    """Podgłaśnia całą wypowiedź do ok. 90% skali przed rozpoznawaniem (ciche mikrofony)."""
    import numpy as np

    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    if peak < 1e-4 or peak >= 0.5:
        return audio
    return (audio * (0.9 / peak)).astype("float32")


def resample(audio, rate: int):
    if rate == SAMPLE_RATE or audio is None or not len(audio):
        return audio
    import numpy as np

    n = int(len(audio) * SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype("float32")


# ---------------- rozpoznawanie mowy ----------------
# Silniki: Whisper (faster-whisper, dokładniejszy) albo zapasowo Vosk (mały, ~50 MB, działa prawie wszędzie).
# Modele trzymamy w folderze aplikacji (dane/modele), nie na dysku C.
_model = None
_engine = ""
_model_lock = threading.Lock()
MODELS_DIR = config.DATA_DIR / "modele"
VOSK_MODEL = "vosk-model-small-pl-0.22"
VOSK_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL}.zip"
VC_REDIST = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


class SpeechLoadError(Exception):
    pass


def model_loaded() -> bool:
    return _model is not None


def engine() -> str:
    return _engine


def _short(e: BaseException) -> str:
    text = f"{type(e).__name__}: {e}".strip()
    if "DLL load failed" in text or "dynamic library" in text or "WinError 126" in text:
        text += f" (zainstaluj Microsoft Visual C++ Redistributable: {VC_REDIST})"
    return text[:300]


def _log_exc(prefix: str) -> None:
    import traceback

    log_error(prefix + "\n" + traceback.format_exc())


def pip_install(pkg: str) -> bool:
    """Doinstalowuje pakiet do środowiska asystenta (.venv). Wynik pip trafia do dane/logi/glos.txt."""
    import subprocess
    import sys

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary",
                            pkg], capture_output=True, text=True, timeout=900, creationflags=flags)
    except Exception as e:
        log_error(f"pip install {pkg}: {e}")
        return False
    if r.returncode != 0:
        log_error(f"pip install {pkg} nie powiódł się:\n{(r.stdout or '')[-1500:]}\n{(r.stderr or '')[-1500:]}")
    import importlib

    importlib.invalidate_caches()
    return r.returncode == 0


def _import_or_install(module: str, pkg: str, progress):
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError as e:
        if not isinstance(e, ModuleNotFoundError) or (e.name or "").split(".")[0] != module:
            raise  # pakiet jest, ale coś w nim nie działa (np. brak DLL) - pip nie pomoże
    progress(f"Instaluję {pkg} (jednorazowo, kilka minut)…", True)
    if not pip_install(pkg):
        raise SpeechLoadError(f"nie udało się zainstalować {pkg} (szczegóły w dane/logi/glos.txt)")
    return importlib.import_module(module)


def _load_whisper(progress):
    import os

    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    fw = _import_or_install("faster_whisper", "faster-whisper", progress)
    root = MODELS_DIR / "whisper"
    root.mkdir(parents=True, exist_ok=True)
    if not any(root.rglob("model.bin")):
        progress(f"Pobieram model mowy Whisper „{config.WHISPER_MODEL}” (ok. 500 MB, tylko za pierwszym razem)…", True)
    kw = dict(compute_type="int8", download_root=str(root))
    try:
        return fw.WhisperModel(config.WHISPER_MODEL, device=config.WHISPER_DEVICE, **kw)
    except Exception:
        if config.WHISPER_DEVICE == "cpu":
            raise
        return fw.WhisperModel(config.WHISPER_MODEL, device="cpu", **kw)


def _download_vosk(progress) -> Path:
    import urllib.request
    import zipfile

    target = MODELS_DIR / VOSK_MODEL
    if (target / "am").exists() or (target / "conf").exists():
        return target
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODELS_DIR / (VOSK_MODEL + ".zip.part")
    progress("Pobieram zapasowy model mowy Vosk (ok. 50 MB)…", True)
    with urllib.request.urlopen(VOSK_URL, timeout=60) as r, tmp.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done, last = 0, -1
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total:
                pct = done * 100 // total
                if pct // 5 != last:
                    last = pct // 5
                    progress(f"Pobieram model mowy Vosk… {pct}%", False)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(MODELS_DIR)
    tmp.unlink(missing_ok=True)
    return target


def _load_vosk(progress):
    vosk = _import_or_install("vosk", "vosk", progress)
    try:
        vosk.SetLogLevel(-1)
    except Exception:
        pass
    return vosk.Model(str(_download_vosk(progress)))


def load_model(progress=None):
    """Wczytuje rozpoznawanie mowy. progress(tekst, do_czatu) dostaje komunikaty o instalacji/pobieraniu.
    Najpierw Whisper; jeśli się nie da - Vosk. Gdy oba zawiodą: SpeechLoadError z prawdziwymi przyczynami."""
    global _model, _engine
    progress = progress or (lambda text, chat=False: None)
    with _model_lock:
        if _model is not None:
            return _model
        errors = []
        order = {"whisper": ["whisper"], "vosk": ["vosk"]}.get(config.STT_ENGINE, ["whisper", "vosk"])
        for name in order:
            try:
                _model = _load_whisper(progress) if name == "whisper" else _load_vosk(progress)
                _engine = name
                log_error(f"rozpoznawanie mowy: {name} gotowe")
                return _model
            except Exception as e:
                _log_exc(f"{name} nie działa:")
                errors.append(f"{name.capitalize()}: {_short(e)}")
                if name == "whisper" and len(order) > 1:
                    progress(f"Whisper nie działa ({_short(e)}). Próbuję zapasowego silnika Vosk…", True)
        raise SpeechLoadError(" | ".join(errors))


def transcribe(audio) -> str:
    """Zamienia nagranie na tekst (po polsku)."""
    if audio is None or len(audio) < SAMPLE_RATE * 0.3:
        return ""
    model = load_model()
    audio = normalize(audio)
    with _model_lock:
        if _engine == "vosk":
            import json

            import numpy as np
            from vosk import KaldiRecognizer

            rec = KaldiRecognizer(model, SAMPLE_RATE)
            rec.AcceptWaveform((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
            return json.loads(rec.FinalResult()).get("text", "").strip()
        segments, _info = model.transcribe(audio, language=config.LANGUAGE, vad_filter=True, beam_size=5)
        return " ".join(s.text.strip() for s in segments).strip()


def log_error(text: str) -> None:
    try:
        from datetime import datetime

        with (config.LOG_DIR / "glos.txt").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
    except OSError:
        pass


class Speaker:
    """Czytanie tekstu na głos przez syntezator Windows (SAPI). Działa w osobnym wątku."""

    def __init__(self):
        self._q: queue.Queue[str | None] = queue.Queue()
        self._speaking = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tts")
        self._thread.start()

    def say(self, text: str):
        # usuwamy znaczniki Markdown i linki, żeby lektor ich nie czytał
        clean = re.sub(r"https?://\S+", "", text)
        clean = re.sub(r"[*#_`>|]", "", clean)
        if clean.strip():
            self._q.put(clean[:1500])

    @property
    def busy(self) -> bool:
        """True, gdy coś jest czytane albo czeka w kolejce (wtedy nie słuchamy, żeby nie słyszeć siebie)."""
        return self._speaking.is_set() or not self._q.empty()

    def _loop(self):
        try:
            import pyttsx3
        except ImportError:
            return
        while True:
            text = self._q.get()
            if text is None:
                return
            self._speaking.set()
            try:
                engine = pyttsx3.init()
                # wybieramy polski głos, jeśli jest zainstalowany (np. Microsoft Paulina)
                for v in engine.getProperty("voices"):
                    label = f"{v.name} {v.id} {getattr(v, 'languages', '')}".lower()
                    if "polish" in label or "pl-pl" in label or "paulina" in label:
                        engine.setProperty("voice", v.id)
                        break
                engine.say(text)
                engine.runAndWait()
                engine.stop()
            except Exception as e:
                print("Błąd syntezy mowy:", e)
            finally:
                time.sleep(0.4)  # pogłos z głośników
                self._speaking.clear()


class Segmenter:
    """Dzieli strumień z mikrofonu na wypowiedzi: mowa -> cisza ~0,8 s = koniec wypowiedzi.

    Czysta logika (bez mikrofonu), żeby dało się ją testować. Bloki to tablice float32 po ~30 ms.
    """

    def __init__(self, block_sec: float = 0.03, end_silence: float = 0.8, min_speech: float = 0.4,
                 max_speech: float = 30.0, preroll: float = 0.3):
        self.block_sec = block_sec
        self.end_blocks = int(end_silence / block_sec)
        self.min_blocks = int(min_speech / block_sec)
        self.max_blocks = int(max_speech / block_sec)
        self.pre_blocks = int(preroll / block_sec)
        self.noise = None  # poziom szumu tła, uczony na bieżąco
        self.reset()

    def reset(self):
        self.pre: list = []
        self.speech: list = []
        self.loud_run = 0
        self.silent_run = 0
        self.active = False

    def threshold(self) -> float:
        return max(0.003, (self.noise or 0.002) * 3.0)

    def feed(self, block):
        """Zwraca gotową wypowiedź (numpy array) albo None."""
        import numpy as np

        rms = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        if not self.active:
            # poziom szumu tła: szybko w dół, bardzo powoli w górę (głośne tło też się "nauczy")
            if self.noise is None:
                self.noise = rms
            elif rms < self.noise:
                self.noise = 0.7 * self.noise + 0.3 * rms
            else:
                self.noise = 0.995 * self.noise + 0.005 * rms
        loud = rms > self.threshold()
        if not self.active:
            self.pre.append(block)
            if len(self.pre) > self.pre_blocks:
                self.pre.pop(0)
            self.loud_run = self.loud_run + 1 if loud else 0
            if self.loud_run >= 3:
                self.active = True
                self.speech = list(self.pre)
                self.silent_run = 0
            return None
        self.speech.append(block)
        self.silent_run = 0 if loud else self.silent_run + 1
        if self.silent_run >= self.end_blocks or len(self.speech) >= self.max_blocks:
            speech_blocks = len(self.speech) - self.silent_run
            audio = np.concatenate(self.speech).flatten()
            self.reset()
            if speech_blocks >= self.min_blocks:
                return audio
        return None


class ContinuousListener(threading.Thread):
    """Słucha cały czas. Każdą wypowiedź zamienia na tekst i przekazuje do on_text(text).

    is_paused() == True -> dźwięk jest ignorowany (np. gdy asystent sam mówi).
    on_state(stan): "loading" (wczytuję rozpoznawanie mowy), "listening", "hearing" (ktoś mówi),
    "thinking" (rozpoznaję), "off". on_level(0..1) - poziom głośności ok. 10 razy na sekundę.
    on_error(tekst) - zrozumiały opis problemu (mikrofon, rozpoznawanie).
    """

    def __init__(self, on_text, is_paused, on_state=None, on_level=None, on_error=None, on_heard=None,
                 device=None, on_progress=None, gain=None):
        super().__init__(daemon=True, name="listener")
        self.on_text = on_text
        self.is_paused = is_paused
        self.on_state = on_state or (lambda s: None)
        self.on_level = on_level or (lambda v: None)
        self.on_error = on_error or (lambda t: None)
        self.on_heard = on_heard or (lambda t: None)  # każdy rozpoznany tekst, także odrzucony
        self.device = device
        self.on_progress = on_progress or (lambda text, chat=False: None)
        self.gain = gain or (lambda: 1.0)  # wzmocnienie (suwak "Czułość mikrofonu"), czytane na bieżąco
        self._stop = threading.Event()
        self._q: queue.Queue = queue.Queue()

    def stop(self):
        self._stop.set()

    def _error(self, text: str, exc: Exception | None = None):
        log_error(text + (f" ({type(exc).__name__}: {exc})" if exc else ""))
        self.on_error(text)

    def run(self):
        try:
            self._run()
        except Exception as e:  # nic nie może zniknąć po cichu
            self._error("Słuchanie zatrzymało się przez błąd.", e)
        finally:
            self.on_state("off")

    def _run(self):
        import numpy as np

        if not model_loaded():
            self.on_state("loading")

            def progress(text, chat=False):
                self.on_progress(text, chat)

            try:
                load_model(progress)
            except Exception as e:
                self._error(f"Nie udało się uruchomić rozpoznawania mowy. Przyczyna: {e}. "
                            "Szczegóły: dane/logi/glos.txt (wyślij ten plik, jeśli nie wiesz, co dalej).", e)
                return
        if self._stop.is_set():
            return
        seg = Segmenter()
        block = int(SAMPLE_RATE * seg.block_sec)

        def cb(indata, frames, time_info, status):
            self._q.put(indata.copy().flatten())

        try:
            stream, rate = open_input(cb, self.device, blocksize=block)
        except Exception as e:
            self._error("Nie mogę otworzyć mikrofonu. " + MIC_HELP, e)
            return
        with stream:
            self.on_state("listening")
            n, peak, start, warned_silence = 0, 0.0, time.monotonic(), False
            hearing = False
            while not self._stop.is_set():
                try:
                    data = self._q.get(timeout=0.5)
                except queue.Empty:
                    if time.monotonic() - start > 5 and n == 0 and not warned_silence:
                        warned_silence = True
                        self._error("Mikrofon nie przesyła dźwięku. " + MIC_HELP)
                    continue
                raw = resample(data, rate)
                raw_rms = float(np.sqrt(np.mean(np.square(raw)))) if len(raw) else 0.0
                data = apply_gain(raw, float(self.gain()))
                rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
                peak = max(peak, raw_rms)
                n += 1
                if n % 3 == 0:
                    self.on_level(level(rms))
                if not warned_silence and time.monotonic() - start > 6 and peak < 0.0003:
                    warned_silence = True
                    self._error("Mikrofon daje samą ciszę - Windows może blokować dostęp albo wybrany jest "
                                "zły mikrofon. " + MIC_HELP)
                if self.is_paused():
                    seg.reset()
                    continue
                audio = seg.feed(data)
                if audio is None and seg.active != hearing:
                    hearing = seg.active
                    self.on_state("hearing" if hearing else "listening")
                if audio is None:
                    continue
                hearing = False
                self.on_state("thinking")
                try:
                    text = transcribe(audio)
                except Exception as e:
                    text = ""
                    self._error("Błąd rozpoznawania mowy.", e)
                self.on_heard(text)
                # odrzucamy typowe "halucynacje" Whispera na szumie
                if text and len(text.strip(" .,!?")) > 1:
                    self.on_text(text)
                self.on_state("listening")
