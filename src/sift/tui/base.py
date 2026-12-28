"""SiftApp: what every Sift app shares (the look, Ctrl+P actions, safe quitting, the message log)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, TypeVar

from textual.app import App, SystemCommand
from textual.binding import Binding
from textual.screen import Screen

from sift.files.settings import settings_problem
from sift.tui.batch import ReportScreen
from sift.tui.help import palette_commands
from sift.tui.progress import WorkScreen

R = TypeVar("R")


class SiftApp(App[R]):
    """Base for Sift's apps: the shared look (sift.tcss), and Sift's actions in Ctrl+P."""

    CSS_PATH = Path(__file__).with_name("sift.tcss")
    BINDINGS = [
        Binding("l", "messages", "Messages", show=False, tooltip="every message shown since Sift started"),
    ]
    abandoned = False  # quit while a read-only job was stuck: the process must not wait for it
    LEVELS = {"warning": "Warning: ", "error": "Error: "}  # in words, not just colour

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.history: list[str] = []  # every notification so far, for l

    def on_mount(self) -> None:
        if problem := settings_problem():
            self.notify(problem, severity="warning", timeout=15)

    def get_system_commands(self, screen: Screen) -> Iterator[SystemCommand]:
        yield from super().get_system_commands(screen)
        yield from palette_commands(screen)

    async def action_quit(self) -> None:
        """Ctrl+Q: never leave a save half done. Scans stop first; saves are waited for."""
        work = next((s for s in self.screen_stack if isinstance(s, WorkScreen)), None)
        if work is not None and work.can_stop and work.stopping:  # asked twice: the job is stuck
            self.abandoned = True  # the caller ends the process; this job writes nothing
            self.exit()
            return
        if work is not None and work.can_stop:
            work.action_stop(quit_after=True)
            self.notify("Stopping... press Ctrl+Q again to quit right away.")
            return
        if work is not None or any(getattr(n, "busy", False) for n in (self, *self.screen_stack)):
            self.notify("Still saving. Sift can quit once this job is done.", severity="warning")
            return
        await super().action_quit()

    def notify(self, message: str, *, markup: bool = False, **kwargs: Any) -> None:
        """Messages quote book titles and file names, so "[...]" in them is never markup.
        Each is also kept, so l can show it again after its toast is gone."""
        level = self.LEVELS.get(kwargs.get("severity", "information"), "")
        self.history.append(f"{datetime.now():%H:%M}  {level}{message}")
        super().notify(message, markup=False, **kwargs)

    def action_messages(self) -> None:
        """l: every message so far, newest last (toasts vanish after a few seconds)."""
        if any(isinstance(s, WorkScreen) for s in self.screen_stack):
            return  # a job's screen closes itself when done, so nothing may cover it
        if not isinstance(self.screen, ReportScreen):
            title = f"Messages ({len(self.history)})" if self.history else "Messages"
            self.push_screen(ReportScreen(title, self.history or ["No messages yet."]))
