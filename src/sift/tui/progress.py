"""A progress screen that runs a slow job (scan, write, batch) in a background thread."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ProgressBar
from textual.worker import Worker, WorkerState

from sift.session import Cancelled, Progress


@dataclass
class Failed:
    """What a WorkScreen closes with when its job raised."""

    error: BaseException


class WorkScreen(ModalScreen[Any]):
    """Shows a progress bar while job(progress) runs; closes with its result (or Failed).
    can_stop: Esc stops the job at its next progress call (only for jobs where that is safe)."""

    DEFAULT_CSS = """
    WorkScreen { align: center middle; }
    #work { width: 76; height: auto; padding: 1 2; }
    #work-stage { color: $text-muted; height: auto; margin: 1 0; }
    #work ProgressBar { width: 100%; }
    #work-hint { color: $text-muted; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "stop", "Stop", show=False)]
    INTERVAL = 0.1  # seconds between screen updates, so the job isn't slowed by redraws

    def __init__(self, title: str, job: Callable[[Progress], Any], can_stop: bool = False) -> None:
        super().__init__()
        self.heading, self.job, self.can_stop = title, job, can_stop
        self.stopping = False  # set from the UI, read by the job's thread
        self.quit_after = False  # the app quits once the job has stopped
        self._last = (0.0, "")

    def compose(self) -> ComposeResult:
        with Vertical(id="work", classes="modal-body") as box:
            box.border_title = Text(self.heading)  # holds a book name
            yield Label("Starting...", id="work-stage")
            yield ProgressBar(total=None, show_eta=False, id="work-bar")
            if self.can_stop:
                yield Label("Esc stops (nothing is left half written)", id="work-hint")

    def on_mount(self) -> None:
        self.run_worker(self._run, thread=True, group="work", exit_on_error=False)

    def _run(self) -> Any:
        """Runs in a background thread."""
        try:
            return self.job(self._progress)
        except Exception as e:  # shown by the caller; the app must keep running
            return Failed(e)

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        """Close once the job is done (closing from inside the job would cancel it)."""
        if event.worker.group == "work" and event.state == WorkerState.SUCCESS:
            if self.quit_after:
                self.app.exit()
            else:
                self.dismiss(event.worker.result)

    def _progress(self, stage: str, done: int, total: int) -> None:
        """Called by the job (in its thread); updates the screen at most every INTERVAL."""
        if self.stopping:
            raise Cancelled
        now = time.monotonic()
        if stage == self._last[1] and now - self._last[0] < self.INTERVAL and done != total:
            return
        self._last = (now, stage)
        self.app.call_from_thread(self._show, stage, done, total)

    def _show(self, stage: str, done: int, total: int) -> None:
        self.query_one("#work-stage", Label).update(Text(stage))
        self.query_one("#work-bar", ProgressBar).update(total=total or None, progress=done)

    def action_stop(self, quit_after: bool = False) -> None:
        """Esc: stop at the next safe point, if this job allows it."""
        if not self.can_stop:
            self.notify("Still saving; this can't be stopped halfway safely.", severity="warning")
            return
        self.stopping, self.quit_after = True, self.quit_after or quit_after
        self.query_one("#work-stage", Label).update(Text("Stopping..."))
