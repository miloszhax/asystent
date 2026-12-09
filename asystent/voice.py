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

    def __init__(self):
        self._chunks: list = []
        self._stream = None

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self):
        import sounddevice as sd

        self._chunks = []

        def cb(indata, frames, time_info, status):
            self._chunks.append(indata.copy())

        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=cb)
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
        return np.concatenate(self._chunks, axis=0).flatten()


_model = None
_model_lock = threading.Lock()


def transcribe(audio) -> str:
    """Zamienia nagranie na tekst (po polsku)."""
    global _model
    if audio is None or len(audio) < SAMPLE_RATE * 0.3:
        return ""
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            _model = WhisperModel(config.WHISPER_MODEL, device="auto", compute_type="int8")
        segments, _info = _model.transcribe(audio, language=config.LANGUAGE, vad_filter=True, beam_size=5)
        return " ".join(s.text.strip() for s in segments).strip()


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
        return max(0.012, (self.noise or 0.004) * 3.0)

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
    """

    def __init__(self, on_text, is_paused, on_state=None):
        super().__init__(daemon=True, name="listener")
        self.on_text = on_text
        self.is_paused = is_paused
        self.on_state = on_state or (lambda s: None)
        self._stop = threading.Event()
        self._q: queue.Queue = queue.Queue()

    def stop(self):
        self._stop.set()

    def run(self):
        import sounddevice as sd

        seg = Segmenter()
        block = int(SAMPLE_RATE * seg.block_sec)

        def cb(indata, frames, time_info, status):
            self._q.put(indata.copy().flatten())

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block, callback=cb):
            self.on_state("listening")
            while not self._stop.is_set():
                try:
                    data = self._q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if self.is_paused():
                    seg.reset()
                    continue
                audio = seg.feed(data)
                if audio is None:
                    continue
                self.on_state("thinking")
                try:
                    text = transcribe(audio)
                except Exception as e:
                    text = ""
                    print("Błąd rozpoznawania mowy:", e)
                # odrzucamy typowe "halucynacje" Whispera na szumie
                if text and len(text.strip(" .,!?")) > 1:
                    self.on_text(text)
                self.on_state("listening")
        self.on_state("off")
