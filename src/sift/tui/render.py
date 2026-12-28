"""Helpers that turn issues into tree labels and preview text."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from rich.text import Text

from sift.clean.issues import TEXT_OPS, Issue, IssueGroup
from sift.common.constants import V_BREAK, V_OBJECT
from sift.tui.theme import style


@dataclass
class NodeRef:
    """What a tree node stands for: a section, a group or one issue."""

    kind: str  # since | section | checker | group | issue
    section: str = ""
    grp: Optional[IssueGroup] = None  # for a group or issue node
    iss: Optional[Issue] = None  # for an issue node
    groups: list[IssueGroup] = field(default_factory=list)  # for a check with several groups

    @property
    def group(self) -> IssueGroup:
        """The group of a group or issue node."""
        if self.grp is None:
            raise ValueError(f"a {self.kind} node has no group")
        return self.grp

    @property
    def issue(self) -> Issue:
        """The issue of an issue node."""
        if self.iss is None:
            raise ValueError(f"a {self.kind} node has no issue")
        return self.iss


def vis(s: str) -> str:
    """Make spaces and special characters visible in previews."""
    return s.replace(" ", "·").replace("\u00a0", "⍽").replace(V_BREAK, "⏎").replace("\t", "→").replace(V_OBJECT, "▣")


def context(i: Issue, width: int = 70) -> Text:
    """Text around an issue, with the change shown in colour."""
    t, s, e = i.para.text, i.f.start, i.f.end
    out = Text(("…" if s > width else "") + t[max(0, s - width) : s].replace(V_BREAK, " "))
    if i.f.op in TEXT_OPS and i.replacement is not None:
        out.append(vis(i.original) or "∅", style=style("sift-removed", "bold strike"))
        out.append(vis(i.replacement) or "∅", style=style("sift-added", "bold"))
    else:
        out.append(vis(i.original) or "⟂", style=style("sift-flagged", "bold"))
    out.append(t[e : e + width].replace(V_BREAK, " ") + ("…" if e + width < len(t) else ""))
    return out
