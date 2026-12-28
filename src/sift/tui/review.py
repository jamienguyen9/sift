"""The review screen: a tree of sections, checks, groups and single places in the book."""

from __future__ import annotations

from typing import Optional

from rich.console import Group as RichGroup
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Footer, Static, Tree
from textual.widgets.tree import TreeNode

from sift.checkers.spelling import ignore_form
from sift.clean.issues import TEXT_OPS, Issue, IssueGroup, Op
from sift.common.filenames import shown_name, with_format
from sift.detect.scan import group_issues
from sift.epub.metadata import BookMeta, read_metadata
from sift.files.settings import load_defaults
from sift.session import Choice, ReviewResult, Scanned, find_send_target, pending_markup
from sift.tui.help import show_help
from sift.tui.metadata import MetadataScreen
from sift.tui.render import NodeRef, context, vis
from sift.tui.screens import ConfirmScreen, EditScreen, FormatScreen
from sift.tui.theme import style
from sift.tui.widgets import AppHeader, Button

INTRO = """\
Each line is one kind of problem in the book, with how often it occurs.
  [x] will be fixed     [ ] won't be
  [-] some of it        (i) info only
Nothing changes until you apply (Ctrl+A); the original is always kept."""

GUIDE = (
    INTRO
    + """

x / space  tick or untick a line
Enter      open it: every place it occurs
e          type your own fix
i          ignore a spelling for good
a / n      tick all / none in the section
?          every key"""
)


REPEATED = "Repeated from your last clean"  # the section of fixes the last clean already chose
SINCE = "New since your last clean"  # the line the other sections sit under, after an update


def _word(issue: Issue) -> Optional[str]:
    """What 'ignore' would remember for an issue; None: not a word."""
    return issue.checker.ignore_word(issue.para, issue.f)


class IssueTree(Tree[NodeRef]):
    """The issue tree, with x/space bound to toggle selection."""

    BINDINGS = [
        Binding("space", "screen.pick", "Toggle", show=False, tooltip="tick or untick the highlighted line"),
        Binding("x", "screen.pick", "Toggle", tooltip="tick or untick the highlighted line"),
    ]

    def render_label(self, node: TreeNode[NodeRef], base_style: Style, style: Style) -> Text:
        """Long labels end in "…" at the right edge instead of scrolling (the preview shows them whole)."""
        label = super().render_label(node, base_style, style)
        if node is self.cursor_node:  # dim text is too faint to read on the cursor's background
            label.spans[:] = [s for s in label.spans if s.style != "dim"]
            if label.style == "dim":
                label.style = ""
        depth, up = 0, node.parent
        while up is not None and up is not self.root:
            depth, up = depth + 1, up.parent
        room = self.scrollable_content_region.width - depth * self.guide_depth
        if room > 1:
            label.truncate(room, overflow="ellipsis")
        return label


class ReviewScreen(Screen[ReviewResult]):
    """Pick the fixes to apply. Closes with a ReviewResult (its choice is None if you quit)."""

    DEFAULT_CSS = """
    ReviewScreen #main { height: 1fr; margin: 0 1; }
    ReviewScreen #tree { width: 60%; }
    ReviewScreen #side { width: 40%; }
    ReviewScreen #preview { height: 1fr; padding: 0 1; overflow-y: auto; }
    ReviewScreen #actions { height: auto; margin: 0 1; }
    ReviewScreen #total { width: 1fr; }  /* wraps rather than lose its end */
    ReviewScreen #actions Button { margin-left: 1; }
    """
    BINDINGS = [
        Binding("e", "edit", "Edit fix", tooltip="type your own replacement for a group or one place"),
        Binding("i", "ignore", "Ignore word", tooltip="never flag this spelling again (names, made-up words)"),
        Binding("a", "section(True)", "All", show=False, tooltip="tick everything in this section"),
        Binding("n", "section(False)", "None", show=False, tooltip="untick everything in this section"),
        Binding("m", "edit_metadata", "Metadata", tooltip="title, authors, series, cover (saved when you apply)"),
        Binding("ctrl+a", "apply", "Apply", tooltip="choose EPUB or KEPUB and write the cleaned book"),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit_review", "Quit", tooltip="leave without changing the book (your picks are kept)"),
    ]
    HELP_TITLE = "Review: keys"
    HELP = INTRO
    MAX_LEAVES = 500

    def __init__(self, scanned: Scanned, saves_to: str = "") -> None:
        super().__init__()
        self.s, self.saves_to = scanned, saves_to
        self.book, self.sections, self.markup = scanned.book, scanned.sections, scanned.markup
        if scanned.replayed:  # shown like the rest, so they can be checked and unticked
            repeated = group_issues([i for i in scanned.issues if i.id in scanned.replayed])
            self.sections = {REPEATED: [g for gs in repeated.values() for g in gs], **scanned.sections}
        all_issues = [i for gs in self.sections.values() for g in gs for i in g.issues]
        self.selected = {i.id for i in all_issues if i.ticked}  # what gets applied, nothing else
        self.book_wide = {i.id for i in all_issues if i.f.op == Op.CONVERT_QUOTES}  # one line, many edits
        self.start = set(self.selected)
        self.new_ignores: set[str] = set()
        self.meta_edit: Optional[BookMeta] = scanned.meta_edit
        self.send_copy = False
        self.edited = False  # a fix was typed with e

    def compose(self) -> ComposeResult:
        yield AppHeader(with_format(self.book.path))
        with Horizontal(id="main"):
            yield IssueTree("Issues", id="tree", classes="section")
            with Vertical(id="side"):
                yield Static(Text(GUIDE), id="preview", classes="section")
        with Horizontal(id="actions"):
            yield Static("", id="total")
            yield Button("Apply", id="apply", variant="success")
            yield Button("Quit", id="quit")  # not red: quitting asks first and keeps your picks
        yield Footer(compact=True, show_command_palette=False)

    def on_mount(self) -> None:
        self.title = f"Sift · {shown_name(self.book.path)}"
        tree = self.query_one(IssueTree)
        tree.border_title = "Issues"
        self.query_one("#preview").border_title = "Preview"
        tree.show_root = False
        tree.root.expand()
        under = tree.root
        for name, groups in self.sections.items():
            if self.s.replayed and name != REPEATED and under is tree.root:
                under = tree.root.add("", data=NodeRef("since"), expand=True)
            s = under.add("", data=NodeRef("section", section=name), expand=name != REPEATED)
            by_checker: dict[str, list[IssueGroup]] = {}
            for g in groups:
                by_checker.setdefault(g.checker.id, []).append(g)
            for gs in by_checker.values():
                if len(gs) == 1:
                    s.add("", data=NodeRef("group", section=name, grp=gs[0]))
                    continue
                c = s.add("", data=NodeRef("checker", section=name, groups=gs))
                for g in gs:
                    c.add("", data=NodeRef("group", section=name, grp=g))
        if self.s.replayed and under is tree.root:
            tree.root.add_leaf(Text("Nothing new since your last clean.", style="dim"))
        if not self.sections:  # only page-structure problems: say so instead of an empty box
            tree.root.add_leaf(Text("No text problems found.", style="dim"))
            self.query_one("#preview", Static).update(
                Text.assemble(
                    ("No text problems found.\n\n", "bold"),
                    f"{self.markup}\n\n" if self.markup else "",
                    ("Press Ctrl+A and tick \u201crepair page structure\u201d to fix these.", "dim")
                    if self.markup
                    else "",
                )
            )
        self.refresh_labels()
        tree.focus()

    # Selection

    def ids(self, ref: NodeRef) -> list[int]:
        """Fixable issue ids under a tree node."""
        if ref.kind == "issue":
            return [] if ref.group.ignored or not ref.issue.fixable else [ref.issue.id]
        groups = self._groups(ref)
        return [i.id for g in groups if not g.ignored for i in g.issues if i.fixable]

    def _groups(self, ref: NodeRef) -> list[IssueGroup]:
        if ref.kind == "group":
            return [ref.group]
        if ref.kind == "checker":
            return ref.groups
        if ref.kind == "since":
            return [g for name, gs in self.sections.items() if name != REPEATED for g in gs]
        return self.sections[ref.section] if ref.kind == "section" else []

    @staticmethod
    def _mark(ids: list[int], k: int) -> str:
        return "(i) " if not ids else "[x] " if k == len(ids) else "[ ] " if k == 0 else "[-] "

    def label(self, ref: NodeRef) -> Text:
        """Tree label: selection mark, how often, then what (the part that tells lines apart)."""
        ids = self.ids(ref)
        k = sum(i in self.selected for i in ids)
        mark = self._mark(ids, k)
        count = style("sift-count")
        if ref.kind in ("section", "since"):
            n = sum(len(g.issues) for g in self._groups(ref))
            name = ref.section or SINCE
            return Text.assemble(mark, (name, "bold"), (f"  {n:,} found · {k:,} ticked", "dim"))
        if ref.kind == "checker":
            n = sum(len(g.issues) for g in ref.groups)
            title = ref.groups[0].checker.title
            return Text.assemble(mark, (f"{n:,}× ", count), title, (f"  ({len(ref.groups)} kinds)", "dim"))
        if ref.kind == "group":
            g = ref.group
            first = g.issues[0]
            arrow = f" → {first.replacement}" if g.checker.id == "spelling" and first.replacement else ""
            nested = self._in_checker(ref)
            what = g.key + arrow if nested else _title_and_key(g) + arrow
            return Text.assemble(
                mark,
                (f"{len(g.issues):,}× ", count),
                ("ignored: " if g.ignored else "", "dim"),
                what,
            )
        i = ref.issue
        return Text.assemble(
            mark,
            (f"{i.para.doc.short} ¶{i.para.index + 1}  ", "dim"),
            vis(i.original)[:30] or "⟂",
            " → ",
            vis(i.replacement or "")[:30],
        )

    def _in_checker(self, ref: NodeRef) -> bool:
        """True if a group sits under a check node (its title is already on the line above)."""
        return sum(g.checker.id == ref.group.checker.id for g in self.sections[ref.section]) > 1

    def restyle(self) -> None:
        """Redraw coloured labels and the preview after the theme changed."""
        self.refresh_labels()
        node = self.query_one(IssueTree).cursor_node
        if node is not None and node.data is not None:
            self.show_preview(node.data)

    def refresh_labels(self, node: Optional[TreeNode] = None) -> None:
        """Redraw labels after the selection changed: all, or only node's branch
        (node, its children and parents), which keeps big books responsive."""
        tree = self.query_one(IssueTree)
        stack = list(tree.root.children) if node is None else [node]
        while stack:
            n = stack.pop()
            if n.data:
                n.set_label(self.label(n.data))
            stack.extend(n.children)
        parent = node.parent if node is not None else None
        while parent is not None and parent is not tree.root:
            if parent.data:
                parent.set_label(self.label(parent.data))
            parent = parent.parent
        self.show_total()

    def show_total(self) -> None:
        """The running total above the buttons."""
        n = len(self.selected - self.book_wide)
        repeated = len(self.selected & self.s.replayed - self.book_wide)
        extra = f" ({repeated:,} repeated)" if repeated else ""
        extra += " and every straight quote made curly" if self.selected & self.book_wide else ""
        extra += " and metadata changes" if self.meta_edit is not None else ""
        self.query_one("#total", Static).update(
            Text.assemble(
                (f"{n:,}", style("sift-count", "bold")),
                f" {'fix' if n == 1 else 'fixes'}{extra} will be applied · Ctrl+A",
            )
        )

    def _section_node(self, section: str) -> Optional[TreeNode]:
        top = self.query_one(IssueTree).root.children
        nodes = [*top, *(c for n in top if n.data and n.data.kind == "since" for c in n.children)]
        return next((n for n in nodes if n.data and n.data.section == section), None)

    def _cursor_ref(self) -> Optional[NodeRef]:
        node = self.query_one(IssueTree).cursor_node
        return node.data if node and node.data else None

    def _target_issues(self, ref: NodeRef) -> list[Issue]:
        if ref.kind == "issue":
            return [ref.issue]
        if ref.kind == "group":
            return list(ref.group.issues)
        return []

    # Events

    def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
        """Add a group's places the first time it opens."""
        ref = event.node.data
        if ref and ref.kind == "group" and not event.node.children:
            for iss in ref.group.issues[: self.MAX_LEAVES]:
                r = NodeRef("issue", section=ref.section, grp=ref.group, iss=iss)
                event.node.add_leaf(self.label(r), data=r)
            extra = len(ref.group.issues) - self.MAX_LEAVES
            if extra > 0:
                event.node.add_leaf(f"… {extra:,} more (ticking the group includes them)")

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        if event.node.data:
            self.show_preview(event.node.data)

    def show_preview(self, ref: NodeRef) -> None:
        """Context for a section, check, group or single place."""
        pv = self.query_one("#preview", Static)
        if ref.kind in ("section", "checker", "since"):
            gs = self._groups(ref)
            head = gs[0].checker.title if ref.kind == "checker" else ref.section or SINCE
            lines = [Text(f"• {len(g.issues):,}× {_title_and_key(g)}") for g in gs[:30]]
            pv.update(RichGroup(Text(head, style="bold"), *lines, Text(""), Text(GUIDE, style="dim")))
        elif ref.kind == "group":
            g = ref.group
            report_only = "" if self.ids(ref) else "For your information: nothing here can be fixed automatically."
            pv.update(
                RichGroup(
                    Text(_title_and_key(g), style="bold"),
                    Text(g.stats(self.book)),
                    Text(g.issues[0].f.message, style="italic"),
                    Text(report_only, style="dim"),
                    *[
                        RichGroup(Text(f"{i.para.doc.short} ¶{i.para.index + 1}", style="dim"), context(i))
                        for i in g.issues[:8]
                        if i.f.op != Op.CONVERT_QUOTES  # one choice for the whole book, not a place in it
                    ],
                )
            )
        else:
            i = ref.issue
            doc = i.para.doc
            pv.update(
                RichGroup(
                    Text(f"{doc.title or doc.label} · paragraph {i.para.index + 1}", style="bold"),
                    Text(doc.href, style="dim"),
                    Text(i.f.message, style="italic"),
                    Text(""),
                    context(i, 300),
                )
            )

    # Actions

    def action_pick(self) -> None:  # not action_toggle: Textual has one
        """x / space: select or unselect the highlighted line."""
        ref = self._cursor_ref()
        if ref:
            ids = self.ids(ref)
            if all(i in self.selected for i in ids):
                self.selected.difference_update(ids)
            else:
                self.selected.update(ids)
            self.refresh_labels(self.query_one(IssueTree).cursor_node)

    def action_section(self, on: bool) -> None:
        """a / n: select all or none in the current section."""
        ref = self._cursor_ref()
        if ref:
            since = ref.kind == "since"
            ids = self.ids(ref if since else NodeRef("section", section=ref.section))
            (self.selected.update if on else self.selected.difference_update)(ids)
            self.refresh_labels(None if since else self._section_node(ref.section))

    def action_edit(self) -> None:
        """e: type your own replacement text."""
        ref = self._cursor_ref()
        targets = [i for i in self._target_issues(ref) if i.f.op in TEXT_OPS] if ref else []
        if ref is None or not targets or (ref.grp and ref.grp.ignored):
            self.notify("Highlight a group or one place with a text fix to edit it.", severity="warning")
            return
        first = targets[0]

        def done(value: Optional[str]) -> None:
            if value is None:
                return
            for i in targets:
                i.custom = value
            self.edited = True
            self.selected.update(i.id for i in targets)
            self.refresh_labels(self._section_node(ref.section))
            self.show_preview(ref)

        what = f"{len(targets):,} places" if len(targets) > 1 else "this place"
        self.app.push_screen(
            EditScreen(
                f"Replace “{first.original}” with … ({what})",
                first.replacement if first.replacement is not None else first.original,
            ),
            done,
        )

    def action_ignore(self) -> None:
        """i: ignore a spelling now and in future scans."""
        ref = self._cursor_ref()
        if not ref or not ref.grp or _word(ref.group.issues[0]) is None:
            self.notify("Ignore works on spelling groups (e.g. character names).", severity="warning")
            return
        g = ref.group
        key = (g.checker.id, g.key)  # after an update its places may be listed as repeated and as new
        twins = [h for gs in self.sections.values() for h in gs if (h.checker.id, h.key) == key]
        ignored = not g.ignored
        for h in twins:
            h.ignored = ignored
        words = {ignore_form(_word(i) or i.original) for h in twins for i in h.issues}  # never the group's label
        if ignored:
            self.new_ignores |= words
            self.selected.difference_update(i.id for h in twins for i in h.issues)
            what = f"“{next(iter(words))}”" if len(words) == 1 else f"These {len(words)} words"
            self.notify(f"{what} will be ignored now and in future scans. Press i again to undo.")
        else:
            self.new_ignores -= words
        self.refresh_labels()

    def action_edit_metadata(self) -> None:
        """m: edit title, authors, series, cover... (saved with the fixes)."""
        current = self.meta_edit or read_metadata(self.book)
        self.app.push_screen(MetadataScreen(current, with_format(self.book.path)), self._metadata_done)

    def _metadata_done(self, meta: Optional[BookMeta]) -> None:
        if meta is not None:
            self.meta_edit = meta
            self.show_total()
            self.notify("Metadata changes will be saved when you apply.")

    def action_apply(self) -> None:
        """Ctrl+A / Apply: choose the output format."""
        if not self.selected and not self.markup and self.meta_edit is None:
            self.notify("Nothing is ticked yet.", severity="warning")
            return
        markup = pending_markup(self.s, self.selected)  # what is left once these fixes are in
        defaults = getattr(self.app, "defaults", None) or load_defaults()  # the library's, if it has them
        screen = FormatScreen(len(self.selected), markup, find_send_target(defaults), defaults, self.saves_to)
        self.app.push_screen(screen, self._format_chosen)

    def _format_chosen(self, result: Optional[tuple[str, bool, bool]]) -> None:
        if result:
            fmt, repair, self.send_copy = result
            self._close((set(self.selected), fmt, repair))

    def action_quit_review(self) -> None:
        """q: leave without changes (asks first if you changed any picks)."""
        if self.selected == self.start and not (self.new_ignores or self.edited or self.meta_edit):
            self._close(None)
            return
        question = "Leave without changing the book?\nYour picks are remembered for next time."
        self.app.push_screen(
            ConfirmScreen(question, yes="Leave", no="Stay"), lambda yes: self._close(None) if yes else None
        )

    def action_help(self) -> None:
        show_help(self)

    def _close(self, choice: Optional[Choice]) -> None:
        self.dismiss(ReviewResult(choice, set(self.selected), set(self.new_ignores), self.meta_edit, self.send_copy))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "apply":
            self.action_apply()
        elif event.button.id == "quit":
            self.action_quit_review()


def _title_and_key(g: IssueGroup) -> str:
    """'Repeated word: "the the"', or just the title when the key only repeats it."""
    title, key = g.checker.title, g.key
    if key.casefold() in title.casefold():
        return title
    return f"{title}: {key}"
