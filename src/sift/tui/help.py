"""The ? screen: every key of the screen you came from (hidden ones too), plus a short guide."""

from __future__ import annotations

from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Iterator, TypeVar

from rich.text import Text
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Label, Static

from sift.tui.theme import style

SKIP_ACTIONS = {"help", "command_palette"}  # listed by hand below


def _our_keys(node: object) -> set[str]:
    """Keys bound by Sift's own classes (not Textual's built-in widget keys)."""
    keys: set[str] = set()
    for cls in type(node).__mro__:
        if cls.__module__.startswith("sift"):
            for b in cls.__dict__.get("BINDINGS", []):
                keys.update(k.strip() for k in (b.key if isinstance(b, Binding) else b[0]).split(","))
    return keys


def key_lines(screen: Screen) -> list[tuple[str, str]]:
    """(keys, what they do) for each Sift key the screen answers to, hidden ones too."""
    merged: dict[tuple[str, str], list[str]] = {}
    ours: dict[int, set[str]] = {}
    for key, active in screen.active_bindings.items():
        b, node = active.binding, active.node
        action = b.action.split(".")[-1]
        if action in SKIP_ACTIONS or not active.enabled or not b.description:
            continue
        if key not in ours.setdefault(id(node), _our_keys(node)):
            continue
        what = b.description + (f": {b.tooltip}" if b.tooltip else "")
        merged.setdefault((what, action), []).append(b.key_display or screen.app.get_key_display(b))
    return [(" / ".join(dict.fromkeys(keys)), what) for (what, _), keys in merged.items()]


class HelpScreen(ModalScreen[None]):
    """Lists the keys of the screen below it, with its guide text (screen.HELP) on top."""

    DEFAULT_CSS = """
    HelpScreen { align: center middle; }
    #help { width: 90; height: 85%; padding: 0 1; }
    #help-keys { height: 1fr; }
    .help-note { color: $text-muted; height: auto; }
    """
    BINDINGS = [Binding("escape", "close", "Close"), Binding("question_mark", "close", "Close")]

    def __init__(self, title: str, guide: str, keys: list[tuple[str, str]]) -> None:
        super().__init__()
        self.heading, self.guide, self.keys = title, guide, keys

    def compose(self) -> ComposeResult:
        text = Text()
        width = max((len(k) for k, _ in self.keys), default=4) + 2
        for key, what in self.keys:
            text.append(key.ljust(width), style=style("sift-count", "bold"))
            text.append(what + "\n")
        text.append("ctrl+p".ljust(width), style=style("sift-count", "bold"))
        text.append("Command palette: search every action by name, change the theme\n")
        with Vertical(id="help", classes="modal-body") as box:
            box.border_title = self.heading
            if self.guide:
                yield Static(Text(self.guide + "\n"), classes="help-note")
            with VerticalScroll(id="help-keys"):
                yield Static(text)
            yield Label("Esc or ? closes this.", classes="help-note")

    def action_close(self) -> None:
        self.dismiss(None)


def show_help(screen: Screen) -> None:
    """Open the help for screen (call from an action on that screen or its app)."""
    guide = getattr(screen, "HELP", "") or getattr(screen.app, "HELP", "")
    title = getattr(screen, "HELP_TITLE", "") or "Keys"
    screen.app.push_screen(HelpScreen(title, guide, key_lines(screen)))


def palette_commands(screen: Screen) -> Iterator[SystemCommand]:
    """Sift's actions on screen, for the Ctrl+P command palette."""
    seen = set()
    for key, active in screen.active_bindings.items():
        b, node = active.binding, active.node
        if not active.enabled or not b.description or b.action in seen or key not in _our_keys(node):
            continue
        seen.add(b.action)
        hint = f"{b.tooltip.capitalize()} (key: {screen.app.get_key_display(b)})" if b.tooltip else ""
        yield SystemCommand(
            b.description,
            hint or f"Key: {screen.app.get_key_display(b)}",
            partial(screen.app.run_action, b.action, node),
        )


R = TypeVar("R")


class SiftApp(App[R]):
    """Base for Sift's apps: the shared look (sift.tcss), and Sift's actions in Ctrl+P."""

    CSS_PATH = Path(__file__).with_name("sift.tcss")
    BINDINGS = [
        Binding("l", "messages", "Messages", show=False, tooltip="every message shown since Sift started"),
    ]
    abandoned = False  # quit while a read-only job was stuck: the process must not wait for it
    LEVELS = {"warning": "Warning: ", "error": "Error: "}  # in words, not just colour

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.history: list[str] = []  # every notification so far, for l

    def get_system_commands(self, screen: Screen) -> Iterator[SystemCommand]:
        yield from super().get_system_commands(screen)
        yield from palette_commands(screen)

    async def action_quit(self) -> None:
        """Ctrl+Q: never leave a save half done. Scans stop first; saves are waited for."""
        from sift.tui.progress import WorkScreen  # here: progress.py is a screen, help.py a base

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

    def notify(self, message: str, *, markup: bool = False, **kwargs) -> None:  # type: ignore[override]
        """Messages quote book titles and file names, so "[...]" in them is never markup.
        Each is also kept, so l can show it again after its toast is gone."""
        level = self.LEVELS.get(kwargs.get("severity", "information"), "")
        self.history.append(f"{datetime.now():%H:%M}  {level}{message}")
        super().notify(message, markup=False, **kwargs)

    def action_messages(self) -> None:
        """l: every message so far, newest last (toasts vanish after a few seconds)."""
        from sift.tui.batch import ReportScreen  # here: batch.py's screens build on this module
        from sift.tui.progress import WorkScreen

        if any(isinstance(s, WorkScreen) for s in self.screen_stack):
            return  # a job's screen closes itself when done, so nothing may cover it
        if not isinstance(self.screen, ReportScreen):
            title = f"Messages ({len(self.history)})" if self.history else "Messages"
            self.push_screen(ReportScreen(title, self.history or ["No messages yet."]))
