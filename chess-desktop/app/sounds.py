"""Move sounds (generated WAVs in assets/sounds)."""
import os
from typing import Dict, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SOUND_DIR = os.path.join(HERE, "..", "assets", "sounds")

SOUNDS = ["move", "capture", "check", "castle", "promote",
          "game_start", "game_end", "illegal", "tick"]

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QSoundEffect

    class SoundManager:
        def __init__(self, enabled: bool = True, volume: float = 0.7):
            self.enabled = enabled
            self._effects: Dict[str, QSoundEffect] = {}
            self._volume = volume

        def _effect(self, name: str) -> Optional[QSoundEffect]:
            if name not in self._effects:
                path = os.path.join(SOUND_DIR, f"{name}.wav")
                if not os.path.isfile(path):
                    return None
                fx = QSoundEffect()
                fx.setSource(QUrl.fromLocalFile(os.path.abspath(path)))
                fx.setVolume(self._volume)
                self._effects[name] = fx
            return self._effects[name]

        def play(self, name: str):
            if not self.enabled:
                return
            fx = self._effect(name)
            if fx is not None:
                fx.play()

        def set_enabled(self, enabled: bool):
            self.enabled = enabled

        def set_volume(self, volume: float):
            self._volume = max(0.0, min(1.0, volume))
            for fx in self._effects.values():
                fx.setVolume(self._volume)

except ImportError:
    class SoundManager:  # pragma: no cover - headless fallback
        def __init__(self, enabled: bool = True, volume: float = 0.7):
            self.enabled = enabled

        def play(self, name: str):
            pass

        def set_enabled(self, enabled: bool):
            self.enabled = enabled

        def set_volume(self, volume: float):
            pass
