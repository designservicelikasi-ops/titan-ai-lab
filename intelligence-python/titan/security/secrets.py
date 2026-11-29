"""Encrypted secret store. The data key is wrapped by DPAPI on Windows, or a 0600 file elsewhere."""

from __future__ import annotations

import ctypes
import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..utils import dumps, loads


def _dpapi(data: bytes, protect: bool) -> bytes:  # pragma: no cover - Windows only
    class Blob(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("pb", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(dst)):
        raise OSError("DPAPI failure")
    try:
        return ctypes.string_at(dst.pb, dst.cb)
    finally:
        kernel32.LocalFree(dst.pb)


class SecretStore:
    def __init__(self, home: Path) -> None:
        self.key_path, self.data_path = home / "secret.key", home / "secrets.enc"
        self._lock = threading.Lock()
        home.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(self._load_key())

    def _load_key(self) -> bytes:
        if self.key_path.exists():
            raw = self.key_path.read_bytes()
            return _dpapi(raw, False) if os.name == "nt" else raw
        key = Fernet.generate_key()
        self._write_private(self.key_path, _dpapi(key, True) if os.name == "nt" else key)
        return key

    @staticmethod
    def _write_private(path: Path, data: bytes) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)

    def _read(self) -> dict[str, str]:
        if not self.data_path.exists():
            return {}
        try:
            return loads(self._fernet.decrypt(self.data_path.read_bytes()).decode(), {})
        except InvalidToken as e:
            raise RuntimeError("le coffre de secrets est illisible (clé différente ou fichier altéré)") from e

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            data = self._read()
            data[name] = value
            self._write_private(self.data_path, self._fernet.encrypt(dumps(data).encode()))

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._read()
            if data.pop(name, None) is not None:
                self._write_private(self.data_path, self._fernet.encrypt(dumps(data).encode()))
