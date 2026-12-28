"""The 'split into volumes' dialog: chapter list, ranges box and a live preview."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Footer, Input, Label, Static, TextArea

from sift.common.textutil import plural
from sift.epub.split import DEFAULT_PATTERN, Contents, SplitError, Volume, plan_volumes, volume_title
from sift.tui.screens import EditDialog
from sift.tui.theme import style
from sift.tui.widgets import Button


@dataclass
class SplitPlan:
    """What the user chose: the volumes and the title pattern."""

    volumes: list[Volume]
    pattern: str


class ChapterTable(DataTable):
    """The chapter list; Enter adds the chapter number to the ranges box."""

    BINDINGS = [Binding("enter", "select_cursor", "Add to ranges")]


class SplitScreen(EditDialog[Optional[SplitPlan]]):
    """Choose chapter ranges for each volume. Closes with a SplitPlan, or None if cancelled."""

    DEFAULT_CSS = """
    SplitScreen { align: center middle; }
    #split-dialog { width: 95%; height: 90%; padding: 0 1; }
    #split-body { height: 1fr; }
    #chapters { width: 1fr; }
    #split-side { width: 52; max-width: 65%; padding-left: 1; }
    #ranges { height: 8; }
    .hint { color: $text-muted; height: auto; }
    #preview-box { height: auto; border: round $panel; }
    #split-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #split-buttons Button { margin-left: 1; }
    """
    BINDINGS = [Binding("ctrl+s", "split", "Split"), Binding("escape", "cancel", "Cancel")]

    def __init__(self, name: str, title: str, contents: Contents) -> None:
        super().__init__()
        self.book_name, self.book_title, self.contents = name, title, contents
        self.plan: Optional[SplitPlan] = None
        self.problem = ""  # why there is no plan

    def compose(self) -> ComposeResult:
        c = self.contents
        how = "numbers from the chapter titles" if c.numbered else "numbered by position"
        with Vertical(id="split-dialog", classes="modal-body") as box:
            box.border_title = "Split into volumes"
            yield Label(Text(f"{self.book_name} · {len(c.chapters)} chapters ({how})"), classes="note")
            with Horizontal(id="split-body"):
                yield ChapterTable(id="chapters", cursor_type="row", zebra_stripes=True)
                with VerticalScroll(id="split-side"):  # scrolls rather than squeeze anything away
                    yield Label("Volumes, one per line:")
                    yield TextArea(id="ranges")
                    with Vertical(id="preview-box"):  # right under the ranges: it says what they make
                        yield Static("", id="preview")
                    yield Label(
                        "1-500: Name   a range, with an optional name\n"
                        "1001-         from 1001 to the last chapter\n"
                        "every 500     equal volumes of 500 chapters\n"
                        "Enter on a chapter adds its number here.",
                        classes="hint",
                    )
                    yield Label("Title pattern ({title} {n} {first} {last} {name}):")
                    yield Input(value=DEFAULT_PATTERN, id="pattern")
            with Horizontal(id="split-buttons"):
                yield Button("Split", id="split", variant="success")
                yield Button("Cancel", id="cancel")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(ChapterTable)
        table.add_columns("No.", "Title", "Files")
        if self.contents.front:
            table.add_row(
                "-", f"(front matter, in every volume: {plural(len(self.contents.front), 'file')})", "", key="front"
            )
        for c in self.contents.chapters:
            table.add_row(str(c.number), Text(c.label), str(len(c.hrefs)), key=str(c.number))
        self.query_one("#ranges", TextArea).focus()
        self.on_resize()
        self.update_preview()

    def on_resize(self) -> None:
        """A short terminal needs the room for the preview."""
        self.query_one("#ranges", TextArea).styles.height = 5 if self.app.size.height < 30 else 8

    def update_preview(self) -> None:
        """Re-plan the volumes and show them (or the problem) under the inputs."""
        text = Text()
        spec = self.query_one("#ranges", TextArea).text
        pattern = self.query_one("#pattern", Input).value
        self.plan = None
        try:
            vols, warnings = plan_volumes(spec, self.contents)
            titles = [volume_title(pattern, self.book_title, v) for v in vols]
        except SplitError as e:
            self.problem = str(e)
            text.append(self.problem, style=style("sift-removed") if spec.strip() else "dim")
        else:
            self.plan = SplitPlan(vols, pattern)
            for v, t in zip(vols, titles):
                text.append(f"Vol. {v.n}  ", style="bold")
                text.append(f"ch. {v.first}-{v.last} ({len(v.chapters)})\n", style=style("sift-count"))
                text.append(f"  {t}\n")
            for w in warnings:
                text.append(f"{w}\n", style=style("sift-flagged"))
        self.query_one("#preview", Static).update(text)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self.update_preview()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.update_preview()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on a chapter: start a range with it, or finish the open range."""
        event.stop()
        number = event.row_key.value
        if number is None or number == "front":
            return
        box = self.query_one("#ranges", TextArea)
        lines = box.text.split("\n")
        if re.search(r"\d+\s*-\s*$", lines[-1]):
            lines[-1] = lines[-1].rstrip() + number
            lines.append("")
        elif lines[-1].strip():
            lines.append(f"{number}-")
        else:
            lines[-1] = f"{number}-"
        box.text = "\n".join(lines)
        self.update_preview()

    def action_split(self) -> None:
        """Ctrl+S / Split: close with the plan if it is valid, or say what is wrong."""
        self.update_preview()
        if self.plan is not None:
            self.dismiss(self.plan)
        else:
            self.notify(self.problem, severity="warning")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_split()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "split":
            self.action_split()
        else:
            self.action_cancel()
