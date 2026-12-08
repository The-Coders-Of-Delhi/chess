"""Persistent app settings (QSettings; falls back to an in-memory dict)."""
from typing import Any, Dict

try:
    from PySide6.QtCore import QSettings

    class Config:
        def __init__(self):
            self._s = QSettings("CodersOfDelhi", "ChessDesktop")

        def get(self, key: str, default: Any = None) -> Any:
            v = self._s.value(key, default)
            return default if v is None else v

        def set(self, key: str, value: Any):
            self._s.setValue(key, value)

        def get_bool(self, key: str, default: bool = False) -> bool:
            v = self._s.value(key, default)
            if isinstance(v, str):
                return v.lower() in ("1", "true", "yes")
            return bool(v)

        def get_int(self, key: str, default: int = 0) -> int:
            try:
                return int(self._s.value(key, default))
            except (TypeError, ValueError):
                return default

        def sync(self):
            self._s.sync()

except ImportError:
    class Config:  # pragma: no cover - headless fallback
        def __init__(self):
            self._d: Dict[str, Any] = {}

        def get(self, key: str, default: Any = None) -> Any:
            return self._d.get(key, default)

        def set(self, key: str, value: Any):
            self._d[key] = value

        def get_bool(self, key: str, default: bool = False) -> bool:
            return bool(self._d.get(key, default))

        def get_int(self, key: str, default: int = 0) -> int:
            try:
                return int(self._d.get(key, default))
            except (TypeError, ValueError):
                return default

        def sync(self):
            pass
