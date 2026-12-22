"""Extra milestones 21–36, appended to the original 20 Click checks."""

MORE_KINDS = "feature change feature fix change feature change feature change change feature fix change feature change change".split()
MORE_TASKS = [
    "In shell_completion.py add choice_items(choice, prefix='', ctx=None) returning a tuple of CompletionItem "
    "objects using the supplied Choice's completion_values with the given prefix and context. Do not alter "
    "Choice.shell_complete or apply constructor limits to this new helper.",
    "Extend choice_items with keyword-only unique=False and limit=None passed through to completion_values. "
    "Preserve validation and default behavior.",
    "Add CompletionItem.to_info_dict(self) returning a fresh dict with only value, type, help. Exclude "
    "arbitrary metadata by default and preserve falsy values.",
    "Fix copy.copy and copy.deepcopy causing RecursionError on CompletionItem. Ensure Python's special "
    "attribute lookups work even before slot initialization. Preserve None for unknown ordinary attributes "
    "and support arbitrary metadata. Do not change copy semantics for nested metadata.",
    "Extend CompletionItem.to_info_dict with keyword-only metadata=False. If true, add the key 'metadata' "
    "containing a shallow dict copy of arbitrary metadata. Keep possible key collisions nested.",
    "Add item_values(items) in shell_completion.py returning an immutable tuple of original CompletionItem "
    "values. Accept single-pass iterables, keep order and repetitions. Do not stringify values.",
    "Add keyword-only kind=None to item_values. If supplied, only select items whose type equals kind. "
    "Preserve default behavior and allow an empty string as the kind.",
    "Implement group_items(items) in shell_completion.py. Consume one-shot iterables once. Return a dict from "
    "type to tuples of the original CompletionItem objects in input order, keeping duplicates.",
    "Extend item_values with keyword-only unique=False. Keep only first occurrences of equal values after "
    "filtering when enabled. Support unhashable values and preserve identity.",
    "Extend item_values with keyword-only limit=None. Validate before iterating. Negative integers raise "
    "ValueError, booleans and other nonintegers TypeError. Cap after filtering and optional deduplication.",
    "In shell_completion.py add item_help(items) returning a tuple of (value, help) pairs for every item whose "
    "help is not None. Include empty help strings, preserve order and support generators.",
    "Fix ZshComplete.format_completion in shell_completion.py. A help string with embedded line breaks "
    "currently breaks the three-line record. Replace each CRLF, CR or LF in help with one space without "
    "changing the item or the placeholder underscore for absent help.",
    "Extend item_help with keyword-only single_line=False. In single-line mode apply the same line-break "
    "rules as ZshComplete without dropping empty strings. Preserve default output.",
    "Add choice_rows(choice, prefix='', ctx=None) in shell_completion.py. Reuse choice_items and "
    "CompletionItem.to_info_dict to return a tuple of independent item dictionaries, preserving display case.",
    "Add keyword-only unique=False and limit=None to choice_rows, forwarding both to choice_items so "
    "validation, deduplication and ordering stay consistent.",
    "In types.py add Choice.completion_rows(self, prefix='', ctx=None) delegating via a local import to "
    "choice_rows with this instance's unique_completions and completion_limit settings. Keep conversion and "
    "shell behavior unchanged. Do not create an import cycle.",
]


def _choice():
    import click
    return click.Choice(["Red", "red", "Rose", "blue"], case_sensitive=False,
                        unique_completions=True, completion_limit=2)


def _items():
    from click.shell_completion import CompletionItem
    return [CompletionItem(["x"], "file", "line\r\ntwo\rthree\nend"),
            CompletionItem("b", "dir"), CompletionItem(["x"], "file", ""), CompletionItem("d", "", "desc")]


def test_step21_choice_items():
    from click.shell_completion import choice_items, CompletionItem
    result = choice_items(_choice(), "R")
    assert isinstance(result, tuple) and all(isinstance(item, CompletionItem) for item in result)
    assert [item.value for item in result] == ["Red", "red", "Rose"]


def test_step22_item_options():
    import pytest
    from click.shell_completion import choice_items
    assert tuple(i.value for i in choice_items(_choice(), unique=True, limit=2)) == ("Red", "Rose")
    with pytest.raises(TypeError):
        choice_items(_choice(), limit=True)


def test_step23_info():
    from click.shell_completion import CompletionItem
    item = CompletionItem(0, "", "", extra=5)
    info = item.to_info_dict()
    assert info == {"value": 0, "type": "", "help": ""}
    info["value"] = "mutated"
    assert item.to_info_dict()["value"] == 0


def test_step24_copy():
    import copy
    from click.shell_completion import CompletionItem
    item = CompletionItem("hi", "file", "ok", group=[1])
    clone, deep = copy.copy(item), copy.deepcopy(item)
    assert clone is not item and clone.group is item.group and clone.missing is None
    assert (deep.value, deep.type, deep.help, deep.group) == ("hi", "file", "ok", [1])
    assert deep.group is not item.group


def test_step25_metadata():
    from click.shell_completion import CompletionItem
    item = CompletionItem("hi", metadata="custom", extra=3)
    info = item.to_info_dict(metadata=True)
    assert info["metadata"] == {"metadata": "custom", "extra": 3}
    info["metadata"].clear()
    assert item.extra == 3 and "metadata" not in item.to_info_dict()


def test_step26_values():
    from click.shell_completion import item_values
    items = _items()
    result = item_values(iter(items))
    assert result == (["x"], "b", ["x"], "d") and result[0] is items[0].value


def test_step27_kind():
    from click.shell_completion import item_values
    assert item_values(_items(), kind="file") == (["x"], ["x"])
    assert item_values(_items(), kind="") == ("d",)


def test_step28_groups():
    from click.shell_completion import group_items
    a, b, c, d = items = _items()
    assert list(group_items(iter(items)).items()) == [("file", (a, c)), ("dir", (b,)), ("", (d,))]


def test_step29_value_unique():
    from click.shell_completion import item_values
    items = _items()
    values = item_values(iter(items), unique=True)
    assert values == (["x"], "b", "d") and values[0] is items[0].value


def test_step30_value_limit():
    import pytest
    from click.shell_completion import item_values
    assert item_values(_items(), limit=0) == ()
    assert item_values(_items(), unique=True, limit=3) == (["x"], "b", "d")
    for bad, exc in [(-1, ValueError), (False, TypeError), (1.1, TypeError)]:
        with pytest.raises(exc):
            item_values([], limit=bad)


def test_step31_help():
    from click.shell_completion import item_help
    assert item_help(iter(_items())) == ((["x"], "line\r\ntwo\rthree\nend"), (["x"], ""), ("d", "desc"))


def test_step32_format():
    import click
    from click.shell_completion import ZshComplete, CompletionItem
    fmt = ZshComplete(click.Command("test"), {}, "test", "_TEST_COMPLETE").format_completion
    item = CompletionItem("hi", help="A\r\nB\nC\rD")
    assert fmt(item) == "plain\nhi\nA B C D" and item.help == "A\r\nB\nC\rD"
    assert fmt(CompletionItem("hi")) == "plain\nhi\n_"


def test_step33_help_single():
    from click.shell_completion import item_help
    assert item_help(iter(_items()), single_line=True) == ((["x"], "line two three end"), (["x"], ""), ("d", "desc"))


def test_step34_rows():
    from click.shell_completion import choice_rows
    rows = choice_rows(_choice(), "r")
    assert rows == tuple(dict(value=v, type="plain", help=None) for v in ("Red", "red", "Rose"))
    rows[0].clear()
    assert rows[1]["value"] == "red"


def test_step35_rows_limit():
    from click.shell_completion import choice_rows
    assert tuple(row["value"] for row in choice_rows(_choice(), unique=True, limit=2)) == ("Red", "Rose")


def test_step36_integration():
    assert _choice().completion_rows() == tuple(dict(value=v, type="plain", help=None) for v in ("Red", "Rose"))
    assert _choice().completion_rows("B") == (dict(value="blue", type="plain", help=None),)
