"""In-process event bus used by every module and the interface."""

from __future__ import annotations

import fnmatch
import logging
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger("titan.events")
Handler = Callable[[str, dict[str, Any]], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: list[tuple[str, Handler]] = []
        self._lock = threading.RLock()

    def subscribe(self, pattern: str, handler: Handler) -> Callable[[], None]:
        entry = (pattern, handler)
        with self._lock:
            self._handlers.append(entry)

        def unsubscribe() -> None:
            with self._lock:
                if entry in self._handlers:
                    self._handlers.remove(entry)

        return unsubscribe

    def publish(self, topic: str, **payload: Any) -> None:
        with self._lock:
            targets = [h for p, h in self._handlers if fnmatch.fnmatchcase(topic, p)]
        for h in targets:
            try:
                h(topic, payload)
            except Exception:  # one faulty listener must not break the others
                log.exception("event handler failed for %s", topic)
