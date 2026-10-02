"""
Utility classes and helper functions for CLI interaction and terminal formatting.
"""

from __future__ import annotations

import asyncio
import itertools
import sys


class LoadingSpinner:
    """Non-blocking animated terminal loading spinner."""

    _active_instance: LoadingSpinner | None = None

    def __init__(self, message: str = "Thinking..."):
        self.message = message
        self._running = False
        self._paused = False
        self._task: asyncio.Task | None = None

    @classmethod
    def pause_active(cls) -> None:
        """Pauses the currently active spinner if one exists."""
        if cls._active_instance:
            cls._active_instance.pause()

    @classmethod
    def resume_active(cls, message: str | None = None) -> None:
        """Resumes the currently active spinner if one exists."""
        if cls._active_instance:
            cls._active_instance.resume(message)

    def pause(self) -> None:
        """Pauses the spinner and clears the active terminal line."""
        self._paused = True
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()

    def resume(self, message: str | None = None) -> None:
        """Resumes the spinner, optionally updating the status message."""
        if message:
            self.message = message
        self._paused = False

    async def _spin(self) -> None:
        chars = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        for char in itertools.cycle(chars):
            if not self._running:
                break
            if not self._paused:
                sys.stdout.write(f"\r\033[K{char} {self.message}")
                sys.stdout.flush()
            try:
                await asyncio.sleep(0.08)
            except asyncio.CancelledError:
                break

    async def __aenter__(self):
        LoadingSpinner._active_instance = self
        self._running = True
        self._paused = False
        self._task = asyncio.create_task(self._spin())
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()
        if LoadingSpinner._active_instance is self:
            LoadingSpinner._active_instance = None
