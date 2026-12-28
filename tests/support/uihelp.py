"""Helpers for driving the apps in tests."""

from __future__ import annotations

import time

from sift.tui.progress import WorkScreen


async def settle(pilot, limit: float = 60) -> None:
    """Wait until background jobs are done and no progress screen is showing."""
    app, start = pilot.app, time.monotonic()
    while True:
        await app.workers.wait_for_complete()
        await pilot.pause()
        if not isinstance(app.screen, WorkScreen):
            await pilot.pause()
            return
        assert time.monotonic() - start < limit, "a job never finished"


async def until(pilot, condition, limit: float = 30) -> None:
    """Let the app run until condition() is true (a held job has started, say)."""
    start = time.monotonic()
    while not condition():
        await pilot.pause(0.01)
        assert time.monotonic() - start < limit, "it never happened"


def messages(app) -> list[str]:
    """The notifications shown so far."""
    return [n.message for n in app._notifications]


def header(app) -> str:
    """The library's folder line, list title and file name, as one string."""
    from sift.tui.library import BookTable
    from sift.tui.widgets import AppHeader

    table = app.query_one(BookTable)
    context = str(app.query_one(AppHeader).query_one("#app-context").render())
    return f"{context} | {table.border_title} | {table.border_subtitle}"


def screen_text(app) -> str:
    """What is on the terminal right now, one line per row (clipped text is not there)."""
    return "\n".join("".join(segment.text for segment in strip) for strip in app.screen._compositor.render_strips())
