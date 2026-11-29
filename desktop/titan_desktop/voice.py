"""Microphone recording (only while the user records) and text-to-speech with the system voices."""

from __future__ import annotations

import tempfile
import wave
from pathlib import Path
from typing import Any

from PySide6.QtCore import QIODevice, QObject, Signal


class Speaker(QObject):
    def __init__(self) -> None:
        super().__init__()
        self._tts: Any = None

    def _engine(self) -> Any:
        if self._tts is None:
            from PySide6.QtTextToSpeech import QTextToSpeech
            if not [e for e in QTextToSpeech.availableEngines() if e != "mock"]:
                raise RuntimeError("aucune voix système disponible")
            self._tts = QTextToSpeech()
        return self._tts

    def locales(self) -> list[tuple[str, Any]]:
        return sorted({loc.name(): loc for loc in self._engine().availableLocales()}.items())

    def voices(self) -> list[tuple[str, Any]]:
        return [(v.name(), v) for v in self._engine().availableVoices()]

    def set_locale(self, name: str) -> None:
        for n, loc in self.locales():
            if n == name:
                self._engine().setLocale(loc)

    def set_voice(self, name: str) -> None:
        for n, v in self.voices():
            if n == name:
                self._engine().setVoice(v)

    def say(self, text: str, rate: float = 0.0) -> None:
        e = self._engine()
        e.stop()  # a new sentence interrupts the previous one
        e.setRate(rate)
        e.say(text[:4000])

    def stop(self) -> None:
        if self._tts is not None:
            self._tts.stop()


class Recorder(QObject):
    """The audio source is created on start() and destroyed on stop(): nothing listens in between."""

    level = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self._source: Any = None
        self._io: QIODevice | None = None
        self._data = bytearray()
        self._format: Any = None

    @property
    def active(self) -> bool:
        return self._source is not None

    def start(self) -> None:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        dev = QMediaDevices.defaultAudioInput()
        if dev.isNull():
            raise RuntimeError("aucun microphone détecté")
        f = QAudioFormat()
        f.setSampleRate(16000)
        f.setChannelCount(1)
        f.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(f):
            f.setSampleRate(dev.preferredFormat().sampleRate())
        self._format, self._data = f, bytearray()
        self._source = QAudioSource(dev, f)
        self._io = self._source.start()
        if self._io is None:
            self._source = None
            raise RuntimeError("microphone inaccessible (autorisation système ?)")
        self._io.readyRead.connect(self._read)

    def _read(self) -> None:
        if self._io is not None and len(self._data) < 16000 * 2 * 120:  # two minutes at most
            self._data += bytes(self._io.readAll().data())

    def stop(self) -> Path:
        if self._source is None:
            raise RuntimeError("aucun enregistrement en cours")
        self._read()
        self._source.stop()
        self._source, self._io = None, None
        path = Path(tempfile.mkstemp(suffix=".wav", prefix="titan-")[1])
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self._format.sampleRate())
            w.writeframes(bytes(self._data))
        return path
