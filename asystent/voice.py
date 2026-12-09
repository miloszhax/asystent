"""Głos: nagrywanie z mikrofonu, rozpoznawanie mowy (lokalnie, faster-whisper) i czytanie odpowiedzi.

Rozpoznawanie mowy działa w całości na komputerze (bez wysyłania nagrań do chmury).
Model Whisper pobiera się automatycznie przy pierwszym użyciu (~500 MB dla 'small').
"""
from __future__ import annotations

import queue
import re
import threading
import time

from . import config

SAMPLE_RATE = 16000


class Recorder:
    """Nagrywanie w trybie: start() ... stop() -> numpy array (float32, 16 kHz, mono)."""

    def __init__(self, device=None):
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
        return resample(np.concatenate(self._chunks, axis=0).flatten(), self._rate)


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


def resample(audio, rate: int):
    if rate == SAMPLE_RATE or audio is None or not len(audio):
        return audio
    import numpy as np

    n = int(len(audio) * SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype("float32")


# ---------------- rozpoznawanie mowy ----------------
_model = None
_model_lock = threading.Lock()


def model_loaded() -> bool:
    return _model is not None


def load_model():
    """Wczytuje Whispera (za pierwszym razem pobiera go z internetu). Na karcie graficznej tylko,
    gdy ASYSTENT_WHISPER_URZADZENIE=cuda/auto - bez bibliotek CUDA kończyło się to cichym błędem."""
    global _model
    with _model_lock:
        if _model is not None:
            return _model
        from faster_whisper import WhisperModel

        device = config.WHISPER_DEVICE
        try:
            _model = WhisperModel(config.WHISPER_MODEL, device=device, compute_type="int8")
        except Exception:
            if device == "cpu":
                raise
            _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        return _model


def transcribe(audio) -> str:
    """Zamienia nagranie na tekst (po polsku)."""
    if audio is None or len(audio) < SAMPLE_RATE * 0.3:
        return ""
    model = load_model()
    with _model_lock:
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
        return max(0.005, (self.noise or 0.003) * 3.0)

    def feed(self, block):
        """Zwraca gotową wypowiedź (numpy array) albo None."""
        import numpy as np

        rms = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        loud = rms > self.threshold()
        if not self.active:
            if not loud:  # uczymy się szumu tylko w ciszy
                self.noise = rms if self.noise is None else 0.95 * self.noise + 0.05 * rms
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
                 device=None):
        super().__init__(daemon=True, name="listener")
        self.on_text = on_text
        self.is_paused = is_paused
        self.on_state = on_state or (lambda s: None)
        self.on_level = on_level or (lambda v: None)
        self.on_error = on_error or (lambda t: None)
        self.on_heard = on_heard or (lambda t: None)  # każdy rozpoznany tekst, także odrzucony
        self.device = device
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
            try:
                load_model()
            except Exception as e:
                self._error("Nie udało się wczytać rozpoznawania mowy (Whisper). Pierwsze uruchomienie pobiera "
                            "ok. 500 MB - sprawdź internet i spróbuj ponownie.", e)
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
                data = resample(data, rate)
                rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
                peak = max(peak, rms)
                n += 1
                if n % 3 == 0:
                    self.on_level(min(1.0, rms * 12))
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
