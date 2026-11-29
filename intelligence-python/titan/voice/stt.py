"""Offline speech-to-text with Vosk. Optional: the module and a small language model are installed by the user.

Text-to-speech lives in the desktop layer (QtTextToSpeech, system voices). The microphone is opened only
while the user holds a recording they started.
"""

from __future__ import annotations

import json
import shutil
import wave
from pathlib import Path

import httpx

from ..documents.extract import check_zip
from ..security.scan import confine

MODELS = {"fr": "vosk-model-small-fr-0.22", "en": "vosk-model-small-en-us-0.15"}
BASE = "https://alphacephei.com/vosk/models/"
MAX_MODEL = 120_000_000


class SpeechUnavailable(RuntimeError):
    pass


class Transcriber:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._models: dict[str, object] = {}

    @staticmethod
    def installed() -> bool:
        try:
            import vosk  # noqa: F401
        except Exception:
            return False
        return True

    def model_path(self, lang: str) -> Path:
        return self.folder / MODELS[lang]

    def ready(self, lang: str) -> bool:
        return self.installed() and (self.model_path(lang) / "am").is_dir()

    def download(self, lang: str, progress=lambda done, total: None) -> Path:
        """Explicit user action (about 40 MB)."""
        name = MODELS[lang]
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f"{name}.zip.part"
        with httpx.stream("GET", f"{BASE}{name}.zip", timeout=60, follow_redirects=True) as r:
            r.raise_for_status()
            total, done = int(r.headers.get("content-length", 0)), 0
            with tmp.open("wb") as f:
                for c in r.iter_bytes():
                    done += len(c)
                    if done > MAX_MODEL:
                        raise SpeechUnavailable("modèle plus volumineux que prévu")
                    f.write(c)
                    progress(done, total)
        stage = self.folder / f"{name}.stage"
        shutil.rmtree(stage, ignore_errors=True)
        with check_zip(tmp) as z:
            for i in z.infolist():
                confine(i.filename, stage)
            stage.mkdir()
            z.extractall(stage)
        shutil.rmtree(self.model_path(lang), ignore_errors=True)
        (stage / name).rename(self.model_path(lang))
        shutil.rmtree(stage, ignore_errors=True)
        tmp.unlink()
        return self.model_path(lang)

    def transcribe(self, wav: Path, lang: str = "fr") -> str:
        if not self.installed():
            raise SpeechUnavailable("module vosk non installé")
        if not self.ready(lang):
            raise SpeechUnavailable(f"modèle vocal « {lang} » non téléchargé")
        import vosk
        vosk.SetLogLevel(-1)
        if lang not in self._models:
            self._models[lang] = vosk.Model(str(self.model_path(lang)))
        try:
            w = wave.open(str(wav), "rb")
        except (wave.Error, EOFError) as e:
            raise ValueError("fichier audio illisible") from e
        with w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise ValueError("audio attendu : WAV mono 16 bits")
            rec = vosk.KaldiRecognizer(self._models[lang], w.getframerate())
            parts = []
            while data := w.readframes(4000):
                if rec.AcceptWaveform(data):
                    parts.append(json.loads(rec.Result()).get("text", ""))
            parts.append(json.loads(rec.FinalResult()).get("text", ""))
        return " ".join(p for p in parts if p)

    def release(self) -> None:
        self._models.clear()


