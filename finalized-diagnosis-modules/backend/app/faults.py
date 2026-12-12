"""Fault and delay injection for the scripted stand-ins, used by the tests to exercise slow and failing providers.
HAWEN_FAULTS="assessment:2,therapy:1,treatment:1" makes the first N calls of that module fail with a retryable timeout;
HAWEN_DELAY_MS adds a pause to every stand-in call. Both are off by default."""
import os
import threading
import time

from .ports import EngineError

_lock = threading.Lock()
_used: dict[str, int] = {}


def _budget(name: str) -> int:
    for part in os.environ.get("HAWEN_FAULTS", "").split(","):
        key, _, n = part.partition(":")
        if key.strip() == name and n.strip().isdigit():
            return int(n)
    return 0


def reset() -> None:
    with _lock:
        _used.clear()


def hit(name: str) -> None:
    if _budget(name + "_daily") and _used.get(name + "_daily", 0) < _budget(name + "_daily"):
        with _lock:
            _used[name + "_daily"] = _used.get(name + "_daily", 0) + 1
        raise EngineError("PROVIDER_QUOTA_DAILY", "The AI provider's daily limit for this key has been reached.", retryable=False)
    delay = int(os.environ.get("HAWEN_DELAY_MS", "0") or 0)
    if delay:
        time.sleep(delay / 1000)
    with _lock:
        if _used.get(name, 0) < _budget(name):
            _used[name] = _used.get(name, 0) + 1
            raise EngineError("ENGINE_TIMEOUT", "Injected timeout.", retryable=True)
