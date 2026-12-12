"""Colour themes: Posting's five (galaxy is the default), Textual's, and yours from ~/.config/sift/themes.toml
(format: see EXAMPLE and the wiki's Settings and Themes page). Every app calls setup_theme() when it starts; the
chosen theme is saved in settings.json."""

from __future__ import annotations

import tomllib
import weakref
from pathlib import Path
from typing import Any, Optional

from textual.app import App
from textual.color import Color, ColorParseError
from textual.theme import BUILTIN_THEMES, Theme

from sift.common.config import config_dir
from sift.files.settings import load_defaults, save_defaults

DEFAULT_THEME = "galaxy"
COLOR_KEYS = (
    *("primary", "secondary", "accent", "foreground", "background", "surface", "panel"),
    *("boost", "success", "warning", "error"),
)

# Colours used outside CSS (previews, counts): a theme variable of the same name, else this colour.
ROLES = {
    "sift-removed": "error",  # text a fix deletes
    "sift-added": "success",  # text a fix inserts
    "sift-flagged": "warning",  # report-only findings, warnings
    "sift-count": "accent",  # counts and chapter ranges
}
STYLES: dict[str, str] = {}  # role -> Rich style string for the current theme
OVERRIDE: Optional[str] = None  # --theme NAME for this run only (not saved)
STARTUP: weakref.WeakKeyDictionary[App, str] = weakref.WeakKeyDictionary()  # set while starting: not a pick to save


def _posting(name: str, background: str, primary: str, foreground: str = "", **colors: Any) -> Theme:
    """A theme from Posting (posting.sh), with Posting's tweaks to Textual's inputs and footer."""
    return Theme(
        name=name,
        dark=True,
        primary=primary,
        background=background,
        foreground=foreground or None,
        variables={
            "input-cursor-background": primary,
            "input-selection-background": f"{primary} 35%",
            "footer-background": "transparent",
            "button-color-foreground": background,
        },
        **colors,
    )


# Posting's themes, by Darren Burns (posting.sh; Apache 2.0 and MIT). galaxy is the default.
OUR_THEMES = [
    _posting(
        "galaxy",
        "#0F0F1F",
        "#C45AFF",
        secondary="#A684E8",
        accent="#FF69B4",
        surface="#1E1E3F",
        panel="#2D2B55",
        success="#00FA9A",
        warning="#FFD700",
        error="#FF4500",
    ),
    _posting(
        "lantern",
        "#17152B",
        "#F6AB6C",
        "#E9E5F4",
        secondary="#86CFE0",
        accent="#F297B5",
        surface="#201D37",
        panel="#322E4F",
        success="#B3D68A",
        warning="#F3D27C",
        error="#F07A82",
    ),
    _posting(
        "aurora",
        "#0A1A2F",
        "#45FFB3",
        secondary="#A1FCDF",
        accent="#DF7BFF",
        surface="#142942",
        panel="#1E3655",
        success="#64FFDA",
        warning="#FFE156",
        error="#FF6B6B",
    ),
    _posting(
        "midnight-ember",
        "#12100E",
        "#FF9A5C",
        secondary="#FFB87A",
        accent="#FF6B9E",
        surface="#1C1814",
        panel="#282220",
        success="#67E4AE",
        warning="#FFC861",
        error="#FF7070",
    ),
    _posting(
        "neon-reef",
        "#0C0E14",
        "#18D5C4",
        "#E0E6F0",
        secondary="#F0728A",
        accent="#4D8BFF",
        surface="#12151E",
        panel="#1A1E2C",
        success="#40E890",
        warning="#F0B840",
        error="#F06070",
    ),
]

EXAMPLE = """\
# Sift themes. Each [table] is a theme; pick it in Settings (s) or with --theme NAME.
# Colours: "#rrggbb", "rgb(1,2,3)" or names like "darkorange". Only "primary" is required;
# missing colours are worked out from it. Set dark = false for light themes.

[sepia]
dark = false
primary = "#704214"
accent = "#a0522d"
foreground = "#3b2f2f"
background = "#f4ecd8"
surface = "#eadfc8"
panel = "#ddd0b3"

[sepia.variables]
sift-removed = "#a52a2a"   # text a fix deletes
sift-added = "#2e6b30"     # text a fix inserts
sift-flagged = "#8b6508"   # report-only findings
sift-count = "#704214"     # counts in the issue tree

[midnight]
primary = "#7aa2f7"
accent = "#bb9af7"
background = "#0f111a"
surface = "#161925"
panel = "#1f2335"
"""


def themes_file() -> Path:
    """~/.config/sift/themes.toml"""
    return config_dir() / "themes.toml"


def _color(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where} must be a colour in quotes")
    try:
        Color.parse(value)
    except ColorParseError:
        raise ValueError(f'{where}: "{value}" is not a colour') from None
    return value


def load_user_themes(path: Optional[Path] = None) -> tuple[list[Theme], list[str]]:
    """Themes from themes.toml, plus a message for each problem (bad themes are skipped)."""
    path = path or themes_file()
    if not path.is_file():
        return [], []
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        return [], [f"{path.name}: {e}"]
    themes, problems = [], []
    for name, table in data.items():
        try:
            if not isinstance(table, dict):
                raise ValueError("must be a [table]")
            unknown = set(table) - set(COLOR_KEYS) - {"dark", "variables"}
            if unknown:
                raise ValueError(f"unknown setting(s): {', '.join(sorted(unknown))}")
            if "primary" not in table:
                raise ValueError('needs at least primary = "#rrggbb"')
            colors: dict[str, Any] = {k: _color(table[k], k) for k in COLOR_KEYS if k in table}
            dark = table.get("dark", True)
            if not isinstance(dark, bool):
                raise ValueError("dark must be true or false")
            variables = table.get("variables", {})
            if not isinstance(variables, dict):
                raise ValueError("[variables] must be a table")
            variables = {k: _color(v, f"variables.{k}") if k in ROLES else str(v) for k, v in variables.items()}
            themes.append(Theme(name=name, dark=dark, variables=variables, **colors))
        except ValueError as e:
            problems.append(f"{path.name} [{name}]: {e}")
    return themes, problems


def available_themes() -> tuple[list[str], list[str]]:
    """(every theme name: Posting's, Textual's, yours; problems in themes.toml)."""
    user, problems = load_user_themes()
    names = [t.name for t in OUR_THEMES] + sorted(BUILTIN_THEMES) + [t.name for t in user]
    return list(dict.fromkeys(names)), problems


def update_styles(theme: Theme) -> None:
    """Work out the Rich styles for Sift's colour roles from a theme."""
    for role, fallback in ROLES.items():
        STYLES[role] = theme.variables.get(role) or getattr(theme, fallback) or ""


def style(role: str, extra: str = "") -> str:
    """Rich style for a colour role, e.g. style('sift-removed', 'bold strike')."""
    color = STYLES.get(role) or {"sift-removed": "red", "sift-added": "green"}.get(role, "yellow")
    return f"{extra} {color}".strip()


def setup_theme(app: App) -> list[str]:
    """Register every theme on app and switch to the chosen one. Returns problems to show."""
    user, problems = load_user_themes()
    for theme in OUR_THEMES + user:
        app.register_theme(theme)
    wanted = OVERRIDE or load_defaults().theme
    if wanted not in app.available_themes:
        problems.append(f'Theme "{wanted}" not found; using {DEFAULT_THEME}.')
        wanted = DEFAULT_THEME
    if app.theme != wanted:  # the change signal clears the marker; no change, no signal
        STARTUP[app] = wanted
    app.theme = wanted
    update_styles(app.current_theme)
    app.theme_changed_signal.subscribe(app, lambda theme: _theme_changed(app, theme))
    return problems


def _theme_changed(app: App, theme: Theme) -> None:
    """Any theme change (Settings, Ctrl+P): update our colours, redraw, and remember it."""
    update_styles(theme)
    for target in [app, *app.screen_stack]:
        restyle = getattr(target, "restyle", None)
        if callable(restyle):
            restyle()  # e.g. the review tree, whose labels carry colours
    if STARTUP.get(app) == theme.name:
        del STARTUP[app]  # the theme setup chose (maybe a fallback): keep your setting
        return
    if OVERRIDE is None:
        d = load_defaults()
        if d.theme != theme.name:
            d.theme = theme.name
            problem = save_defaults(d)
            if problem:
                app.notify(problem, severity="warning", timeout=10)


def write_example() -> Path:
    """Create themes.toml with two example themes (never overwrites an existing file)."""
    path = themes_file()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE, "utf-8")
    return path
