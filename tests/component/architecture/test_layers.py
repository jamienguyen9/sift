"""Which package may import which, so the layers in CLAUDE.md stay true."""

from __future__ import annotations

import ast
from pathlib import Path

import sift

ROOT = Path(sift.__file__).parent
UI_FREE = ("checkers", "clean", "common", "detect", "device", "epub", "files", "session")


def imports(path: Path, typing_too: bool = False) -> set[str]:
    """The modules a file imports ('from sift import x' counts as sift.x)."""
    found: set[str] = set()
    stack: list[ast.AST] = [ast.parse(path.read_text("utf-8"))]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test) and not typing_too:
            stack += node.orelse
            continue
        if isinstance(node, ast.ImportFrom) and node.module:
            found |= {f"sift.{a.name}" for a in node.names} if node.module == "sift" else {node.module}
        elif isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        stack += ast.iter_child_nodes(node)
    return found


def package_imports() -> dict[str, set[str]]:
    """Which other sift packages each package imports when it runs."""
    graph: dict[str, set[str]] = {}
    for path in ROOT.rglob("*.py"):
        package = path.relative_to(ROOT).parts[0].removesuffix(".py")
        used = {m.split(".")[1] for m in imports(path) if m.startswith("sift.")}
        graph.setdefault(package, set()).update(used - {package})
    return graph


def test_packages_never_import_each_other_in_a_circle():
    graph = package_imports()

    def reaches(start: str, goal: str, seen: set[str]) -> bool:
        following = graph.get(start, set()) - seen
        seen |= following
        return goal in following or any(reaches(p, goal, seen) for p in following)

    assert [p for p in sorted(graph) if reaches(p, p, set())] == []


def test_only_the_ui_imports_textual():
    for package in UI_FREE:
        for path in (ROOT / package).rglob("*.py"):
            assert not any(m.split(".")[0] == "textual" for m in imports(path, typing_too=True)), path


def test_the_book_format_code_needs_only_common():
    assert package_imports()["epub"] <= {"common"}


def test_apply_knows_no_particular_checker():
    used = imports(ROOT / "clean" / "apply.py", typing_too=True)
    assert not any(m.startswith("sift.checkers") for m in used)
