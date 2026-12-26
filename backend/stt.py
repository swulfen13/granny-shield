"""Local speech-to-text with faster-whisper – no audio leaves the computer.

The browser streams raw 16 kHz mono 16-bit PCM over a WebSocket.
LiveTranscriber keeps a rolling window: it re-transcribes the newest
audio every ~2 s and "commits" the text once the window is long enough,
so the transcript grows during the call.

Model size via env OMA_SCHILD_WHISPER (tiny/base/small/medium, default small).
On a PC with an NVIDIA GPU it runs on CUDA automatically.
"""
from __future__ import annotations

import os
import threading

import numpy as np

SAMPLE_RATE = 16000
MODEL_SIZE = os.getenv("OMA_SCHILD_WHISPER", "small")

_model = None
_lock = threading.Lock()


def available() -> bool:
    # cheap check: don't import the (slow) library just to answer /api/health
    import importlib.util
    return importlib.util.find_spec("faster_whisper") is not None


def get_model():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            try:
                m = WhisperModel(MODEL_SIZE, device="cuda", compute_type="float16")
                list(m.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32))[0])  # CUDA libs really work?
                _model = m
                print(f"[stt] whisper {MODEL_SIZE} on GPU")
            except Exception as exc:
                print(f"[stt] GPU not usable ({exc.__class__.__name__}), using CPU")
                _model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
        return _model


def transcribe(audio: np.ndarray, lang: str = "de") -> str:
    if audio.size < SAMPLE_RATE // 2:
        return ""
    segments, _ = get_model().transcribe(
        audio, language=lang, beam_size=1, vad_filter=True, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments).strip()


class LiveTranscriber:
    """Feed PCM bytes, get the growing transcript back."""

    def __init__(self, lang: str = "de", step_s: float = 2.0, window_s: float = 12.0,
                 transcribe_fn=transcribe):
        self.lang = lang
        self.step = int(step_s * SAMPLE_RATE)
        self.window = int(window_s * SAMPLE_RATE)
        self.transcribe_fn = transcribe_fn
        self.pending = np.zeros(0, dtype=np.float32)
        self.committed = ""
        self.pending_text = ""
        self._since_last = 0

    def feed(self, pcm16: bytes) -> str | None:
        """Add audio. Returns the full transcript when it was updated, else None."""
        chunk = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        self.pending = np.concatenate([self.pending, chunk])
        self._since_last += chunk.size
        if self._since_last < self.step:
            return None
        self._since_last = 0
        self.pending_text = self.transcribe_fn(self.pending, self.lang)
        if self.pending.size >= self.window:
            # commit this window, keep the last 0.5 s so words at the edge aren't cut
            self.committed = (self.committed + " " + self.pending_text).strip()
            self.pending_text = ""
            self.pending = self.pending[-SAMPLE_RATE // 2:]
        return self.text

    def flush(self) -> str:
        if self.pending.size:
            self.pending_text = self.transcribe_fn(self.pending, self.lang)
        return self.text

    @property
    def text(self) -> str:
        return (self.committed + " " + self.pending_text).strip()
