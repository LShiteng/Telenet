"""Windows execution-state guard to prevent sleep/display-off during recording."""

from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


class PowerGuard:
    """Prevents Windows system sleep and monitor power-off while active."""

    def __init__(self) -> None:
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def acquire(self) -> None:
        if self._active:
            return
        try:
            flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
            self._active = True
            logger.info("PowerGuard acquired: system sleep & display-off prevented.")
        except Exception as exc:
            logger.warning("PowerGuard acquire failed: %s", exc)

    def release(self) -> None:
        if not self._active:
            return
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            self._active = False
            logger.info("PowerGuard released.")
        except Exception as exc:
            logger.warning("PowerGuard release failed: %s", exc)
