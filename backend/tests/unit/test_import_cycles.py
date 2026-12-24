"""No module of `app` takes a name from a module that is still loading.

`from app.services.reviews import display_names` fails if `reviews`, directly or through others,
imports the caller: it works or breaks depending on which is loaded first. The API started, while
the worker could not load its jobs ("partially initialized module"). `from app.services import
reviews` is safe in a cycle. Imports inside a function or under TYPE_CHECKING run later and don't
count."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).parents[2] / "app"
pytestmark = pytest.mark.unit


def _modules() -> dict[str, Path]:
    found = {}
    for path in APP.rglob("*.py"):
        parts = path.relative_to(APP.parent).with_suffix("").parts
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return found


def _imports(body: list[ast.stmt], known: set[str]) -> tuple[set[str], set[str]]:
    """(every module loaded, those a name is taken from)."""
    loaded: set[str] = set()
    named: set[str] = set()
    for node in body:
        if isinstance(node, ast.Import):
            loaded |= {a.name for a in node.names if a.name in known}
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                child = f"{node.module}.{alias.name}"
                if child in known:
                    loaded.add(child)
                elif node.module in known:
                    named.add(node.module)
    return loaded | named, named


def unsafe_imports(sources: dict[str, str]) -> list[tuple[str, str]]:
    """(importer, module) pairs where the module leads back to the importer."""
    found = {name: _imports(ast.parse(text).body, set(sources)) for name, text in sources.items()}

    def leads_to(start: str, goal: str) -> bool:
        seen, todo = {start}, [start]
        while todo:
            for step in found[todo.pop()][0] - seen:
                if step == goal:
                    return True
                seen.add(step)
                todo.append(step)
        return False

    return sorted((a, b) for a, (_, named) in found.items() for b in named if leads_to(b, a))


def test_a_name_taken_from_a_loading_module_is_found() -> None:
    sources = {"p": "", "p.a": "from p.b import f", "p.b": "from p import c", "p.c": "import p.a"}
    assert unsafe_imports(sources) == [("p.a", "p.b")]


def test_a_cycle_of_whole_modules_is_allowed() -> None:
    sources = {"p": "", "p.a": "from p import b", "p.b": "from p import a"}
    assert unsafe_imports(sources) == []


def test_no_module_of_the_app_depends_on_the_import_order() -> None:
    sources = {name: path.read_text(encoding="utf-8") for name, path in _modules().items()}
    assert unsafe_imports(sources) == []


def test_the_app_is_really_read() -> None:
    assert {"app.main", "app.jobs.worker", "app.services.reviews"} <= set(_modules())
