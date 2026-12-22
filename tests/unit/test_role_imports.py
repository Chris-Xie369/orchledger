"""Resolve static imports only among already approved, in-memory files."""
import pytest

from core import ledger, role_imports


EXTRA = b"\ndef unrelated(): return '" + b"padding " * 200 + b"'\n"
ENTRY = "src/p/app.py"
HELPER = "src/p/helper.py"


@pytest.mark.parametrize("statement,call", [
    ("from .helper import normalize as clean", "clean()"),
    ("from . import helper as h", "h.normalize()"),
    ("from p import helper", "helper.normalize()"),
    ("import p.helper as h", "h.normalize()"),
    ("import p.helper", "p.helper.normalize()"),
    ("from p.helper import normalize", "normalize()"),
])
def test_only_used_aliases_reach_approved_definitions(statement, call):
    sources = {ENTRY: (f"{statement}\nfrom .unused import stuff\ndef main(): return {call}\n"
                       "def omit(): return stuff()\n").encode() + EXTRA,
               HELPER: b"from .base import K\ndef normalize(): return K\n" + EXTRA,
               "src/p/base.py": b"K = 13\n" + EXTRA,
               "src/p/unused.py": b"def stuff(): pass"}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert list(views) == ["src/p/base.py", HELPER, ENTRY]
    assert all(b"unrelated" not in text for text in views.values())
    assert b"def normalize" in views[HELPER] and b"K = 13" in views["src/p/base.py"]
    assert stats == dict(dependency_paths=["src/p/base.py", HELPER], ambiguous_imports=0,
                         import_edges=[[ENTRY, HELPER], [HELPER, "src/p/base.py"]])


def test_package_reexport_and_nested_relative_import_do_not_execute_source(tmp_path):
    marker = tmp_path / "executed"
    sources = {ENTRY: b"from .tools import apply\ndef main(): return apply()",
               "src/p/tools/__init__.py": b"from .api import run as apply\n",
               "src/p/tools/api.py": b"def run():\n    from ..helper import limit\n    return limit\n" + EXTRA,
               HELPER: f"open({str(marker)!r}, 'w').close()\nlimit = 14\n".encode() + EXTRA}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert not marker.exists()
    assert b"limit = 14" in views[HELPER] and b"open(" not in views[HELPER]
    assert len(stats["dependency_paths"]) == 3


def test_cycle_widens_partial_root_without_losing_direct_or_fallback_content():
    sources = {ENTRY: b"from .helper import run\ndef main(): return run()\nLOCAL = 42\n" + EXTRA,
               HELPER: b"from .app import LOCAL\ndef run(): return LOCAL\n" + EXTRA}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert b"LOCAL = 42" in views[ENTRY] and b"def main()" in views[ENTRY] and b"unrelated" not in views[ENTRY]
    assert stats["import_edges"] == [[ENTRY, HELPER], [HELPER, ENTRY]]
    full, _ = role_imports.resolve(sources, [ENTRY], "unknown")
    assert full[ENTRY] == sources[ENTRY]


def test_package_name_collision_is_visible_and_relative_name_is_unambiguous():
    sources = {ENTRY: b"from p.helper import clean\ndef main(): return clean()",
               HELPER: b"def clean(): return 1", "p/helper.py": b"def clean(): return 2"}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert list(views) == [ENTRY] and stats["ambiguous_imports"] == 1
    sources[ENTRY] = sources[ENTRY].replace(b"from p.", b"from .")
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert list(views) == [HELPER, ENTRY] and stats["ambiguous_imports"] == 0


def test_dependency_does_not_broaden_pool_or_follow_dynamic_paths():
    sources = {ENTRY: b"import importlib\nfrom os import getenv\n"
                      b"def main(): return importlib.import_module(getenv('MOD'))",
               HELPER: b"raise ValueError('unrelated')"}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert views == {ENTRY: sources[ENTRY]} and stats["import_edges"] == []


def test_unused_dotted_sibling_and_unrelated_method_do_not_expand_the_view():
    sources = {ENTRY: b"import p.helper\nimport p.other\ndef main(): return p.helper.check()",
               HELPER: (b"def check(): return True\nclass Unrelated:\n    def check(self): return False\n"
                        + EXTRA),
               "src/p/other.py": b"def check(): return False"}
    views, stats = role_imports.resolve(sources, [ENTRY], "main")
    assert stats["dependency_paths"] == [HELPER]
    assert b"def check()" in views[HELPER] and b"Unrelated" not in views[HELPER]


@pytest.mark.parametrize("use", ["call(p.helper)", "call(p.helper) + p.helper.check()"])
def test_bare_module_passed_as_an_argument_falls_back_to_the_whole_module(use):
    sources = {ENTRY: f"import p.helper\ndef main(call): return {use}".encode(),
               HELPER: b"def check(): return 1\n" + EXTRA}
    views, _ = role_imports.resolve(sources, [ENTRY], "main")
    assert views[HELPER] == sources[HELPER]


def test_dependency_graph_bound_is_explicit():
    sources = {f"m{i}.py": f"from m{i+1} import x\ny = x\n".encode() for i in range(258)}
    with pytest.raises(ledger.LedgerError, match="Narrow the candidate"):
        role_imports.resolve(sources, ["m0.py"], "y")
