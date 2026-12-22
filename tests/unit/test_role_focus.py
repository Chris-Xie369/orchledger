"""On-demand Python references keep source bytes without running the module."""
import hashlib

import pytest

from core import role_delta, role_focus


UNUSED = b"def unrelated():\n    return '" + b"padding" * 300 + b"'\n"


def test_qualified_method_keeps_its_class_decorators_and_local_dependencies():
    code = (
        b"from __future__ import annotations\r\n"
        b"import unavailable as lib\r\n"
        b"if lib.TYPE_CHECKING:\r\n    from .types import Result\r\n"
        b"class Parent: pass\r\n"
        b"VALUE: int = 4\r\n"
        b"def _helper():\r\n    return lib.foo(VALUE)\r\n"
        b"def decorate(cls): return cls\r\n"
        b"@(\r\n    decorate\r\n)\r\n"
        b"class Choice(Parent):\r\n"
        b"    def convert(self) -> Result:\r\n        return _helper()\r\n"
        b"    def other(self): return 1\r\n"
    )
    raw = UNUSED + code + b"class Other:\n    def convert(self): return 2\n" + UNUSED
    view = role_focus.select("src/types.py", raw, "Change Choice.convert and add accepted_values().")
    assert view.startswith(b"# Partial") and view.count(b"# ... omitted ...") == 2
    assert code in view and b"unrelated" not in view and b"class Other" not in view


def test_bare_method_async_overloads_assignments_and_new_api_kept():
    code = (
        b"LEFT, _RIGHT = (0, 1)\n"
        b"class Project:\n    async def lookup(self): return _RIGHT\n"
        b"@overload\ndef public(): ...\n"
        b"async def public(): return LEFT\n"
    )
    query = "Extend lookup and public with fetch_all"
    raw = UNUSED + code
    initial = role_focus.select("mod.py", raw, query)
    assert code in initial and b"unrelated" not in initial
    updated = role_focus.select("mod.py", raw + b"def fetch_all(): return public()", query)
    assert updated == initial + b"def fetch_all(): return public()"
    assert b"LEFT, _RIGHT" in role_focus.select("mod.py", raw, "_RIGHT")
    assert b"class Project" not in role_focus.select("mod.py", raw, "_RIGHT")


def test_omitted_changes_are_stable_and_selected_changes_replay():
    code = b"def chosen():\n" + b"".join(f"    flag_{n} = {n}\n".encode() for n in range(150))
    raw = UNUSED + code + UNUSED
    view = role_focus.select("a.py", raw, "chosen")
    assert view != raw
    assert role_focus.select("a.py", b"# new\n" + raw, "chosen") == view
    new = role_focus.select("a.py", raw.replace(b"flag_12 ", b"flag_new "), "chosen")
    start, end = [hashlib.sha256(data).hexdigest() for data in (view, new)]
    _, index = role_delta.update("a.py", view, start, None, {}, 4096, len(view))
    patch, _ = role_delta.update("a.py", new, end, start, index, 4096, len(new))
    assert role_delta.replay(view, patch) == new


def test_selection_follows_cycles_and_does_not_execute_source(tmp_path):
    marker = tmp_path / "should_not_exist"
    script = f"open({str(marker)!r}, 'w').close()\n".encode()
    functions = "def 入口(): return _inner()\ndef _inner(): return 入口()\n".encode()
    actual = role_focus.select("a.py", script + functions + UNUSED, "修复 入口 的问题")
    assert not marker.exists() and functions in actual and script not in actual


@pytest.mark.parametrize("name,raw,query", [
    ("test.txt", UNUSED + b"answer = 42", "answer"),
    ("test.py", UNUSED + b"answer = 42", "answering"),
    ("test.py", UNUSED + b"answer = 42", ""),
    ("test.py", UNUSED + b"answer = ", "answer"),
    ("test.py", UNUSED + b"answer = 42\n\xff", "answer"),
    ("test.py", b"answer = 42", "answer"),
    ("test.py", b"\n" * 4096 + b"answer = 42", "answer"),
    ("test.py", b"#" + b"x" * 262144 + b"\nanswer = 42", "answer"),
    ("test.py", b"values = [" + b"1," * 20100 + b"]\nanswer = 42", "answer"),
])
def test_fallback_returns_exact_approved_input(name, raw, query):
    assert role_focus.select(name, raw, query) == raw


@pytest.mark.parametrize("query", [
    "src/tools.py", "Inspect `src/tools.py`.", "(src/tools.py)", "src/tools.py:24",
    "See src/tools.py, then continue.", "查阅【src/tools.py】。",
])
def test_candidate_path_matches_without_parsing_source(query):
    assert role_focus.matches("src/tools.py", b"invalid syntax!", query)
    assert role_focus.matches("docs/overview.txt", b"guide", "Review docs/overview.txt.")
    assert role_focus.matches("my docs/new file.txt", b"", "Check `my docs/new file.txt`.")


@pytest.mark.parametrize("query", [
    "tools.py", "../src/tools.py", "/src/tools.py", "./src/tools.py", "old/src/tools.py",
    r"other\src/tools.py", "old-src/tools.py", "https://example.org/src/tools.py",
    "src/tools.py.old", "src/tools.py/child", "src/tools.pyx", "src/tools.py_renamed",
    "src/toolsXpy", "Check SRC/tools.py", "src/tools.py-more", "C:src/tools.py",
])
def test_candidate_path_requires_the_whole_exact_relative_name(query):
    # Even when the file stem is also a local symbol, a different path is not a match.
    assert not role_focus.matches("src/tools.py", b"def tools(): pass", query)


@pytest.mark.parametrize("query", [
    "Inspect Widget.render", "render()", "Review _MAX", "Inspect do_work", "Read `get`", "get()",
])
def test_candidate_names_include_classes_methods_and_assignments_even_for_tiny_files(query):
    raw = b"_MAX: int = 4\nclass Widget:\n    def render(self): pass\nasync def do_work(): pass\ndef get(): pass\n"
    assert role_focus.matches("src/a.py", raw, query)


@pytest.mark.parametrize("query", ["get the name", "update value", "read", "TARGETED", "Other.render", ""])
def test_candidate_rejects_prose_and_wrong_owner(query):
    raw = b"TARGET = 1\nclass Model:\n    def render(self): pass\nname = 0\ndef get(): pass\ndef update(): pass\n"
    assert not role_focus.matches("src/a.py", raw, query)


def test_ambiguous_inputs_fall_back_in_opposite_directions_for_candidates_and_required_files():
    for name, raw in [("a.py", b"def target("), ("a.md", b"def target(): pass"),
                      ("a.py", b"target = 1\n" + b"\n" * 4096), ("a.py", b"\xff")]:
        assert not role_focus.matches(name, raw, "Inspect target")
        assert role_focus.matches(name, raw, "Inspect " + name)
        assert role_focus.select(name, raw, "Inspect target") == raw


def test_traceback_does_not_expand_a_named_class_to_every_homonym():
    raw = (b"class Choice:\n    def convert(self): pass\n"
           b"class Other:\n    def convert(self): pass\n" + UNUSED)
    query = "Fix Choice.convert.\nsrc/types.py:89: in convert\n    self.convert()"
    focused = role_focus.select("types.py", raw, query)
    assert b"class Choice" in focused and b"class Other" not in focused
    for general in ("convert()", query + " Compare Other.convert as well"):
        shared = role_focus.select("types.py", raw, general)
        assert b"class Choice" in shared and b"class Other" in shared
