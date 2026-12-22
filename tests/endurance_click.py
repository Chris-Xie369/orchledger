"""Copy to tests/test_orch_contract.py inside an isolated Click 8.2.1 checkout."""

import enum

FOCUS = "Choice Choice.accepted_values"
KINDS = [
    "feature", "fix", "change", "feature", "feature",
    "feature", "fix", "feature", "change", "change",
    "feature", "fix", "feature", "change", "change",
    "feature", "change", "fix", "feature", "change",
]
TASKS = [
    "Implement Choice.accepted_values(ctx=None), returning a tuple of normalized strings in declaration order, "
    "including duplicates. Honor normalize_choice overrides, enum names, context and case sensitivity. Keep existing "
    "conversion, messages, help and shell behavior unchanged.",
    "Fix Choice.convert for equal objects with different CLI spellings such as 1 and True. Successful matches "
    "must also support lists and return the first matching original object. Keep the existing failure path, "
    "_normalized_mapping, help, messages and shell completion untouched in this step.",
    "Add keyword-only unique=False to Choice.accepted_values. With unique=True, deduplicate after normalization "
    "using the first occurrence order. Default calls must still retain every occurrence. Leave conversion and "
    "display behavior alone.",
    "Add Choice.duplicate_values(ctx=None) to diagnose collisions. Return a tuple of normalized strings occurring "
    "more than once, each reported once in order of its first appearance. Include collisions caused by context.",
    "Add Choice.require_unique(ctx=None) for validating a command definition. Return None on success. Otherwise "
    "raise ValueError mentioning every duplicate normalized spelling from duplicate_values in order. This check "
    "is opt-in and must leave ordinary Choice construction and conversion permissive.",
    "Implement Choice.resolve_all(value, ctx=None). Return a tuple of all original choices whose normalized text "
    "exactly equals the normalized input, in declaration order. Unknown inputs return an empty tuple. Support "
    "unhashable choices and preserve identity.",
    "Fix Choice.get_metavar to show all normalized labels in declaration order, even for equal objects with "
    "different spellings and unhashable objects. Preserve required argument braces and hidden-choice type labels. "
    "Keep missing and invalid messages, the private mapping and shell behavior unchanged for now.",
    "Add Choice.matching_choices(prefix, ctx=None). Return a tuple of original choices whose normalized "
    "spelling starts with the normalized prefix. Preserve identity, order and duplicates. An empty prefix "
    "selects all choices. Do not change shell completion.",
    "Extend Choice.matching_choices with keyword-only unique=False. When enabled, keep the first matching "
    "original object for each normalized spelling. Respect the context and handle unhashable choices without "
    "changing the default result.",
    "Extend Choice.matching_choices with keyword-only limit=None. Apply the limit after filtering and optional "
    "deduplication. Zero returns an empty tuple. Reject negative integers with ValueError and non-integers, "
    "including booleans, with TypeError. None remains unlimited.",
    "Add Choice.completion_values(prefix, ctx=None, *, unique=False, limit=None). Return a tuple of strings for "
    "matching_choices with the same options. Render enum names and otherwise str(original), preserving original "
    "case. Keep the existing shell_complete implementation for this step.",
    "Repair Choice.get_missing_message and get_invalid_choice_message for lists and equal objects with distinct "
    "spellings. Show all normalized labels in order and retain existing translated wording. Invalid convert calls "
    "with unhashable choices must now raise click.BadParameter. Keep shell completion unchanged.",
    "Implement Choice.convert_many(values, ctx=None). Consume any iterable once, converting each entry exactly as "
    "Choice.convert would with param=None. Return a tuple of original objects in order, retaining repetitions. "
    "Propagate the first BadParameter.",
    "Extend Choice.convert_many with keyword-only skip_invalid=False. When enabled, skip only entries that raise "
    "BadParameter during conversion. Keep the order of all successes and propagate unrelated exceptions. Default "
    "behavior remains fail-fast.",
    "Extend Choice.convert_many with keyword-only unique=False. When enabled, keep only the first successful "
    "result per normalized spelling. Combine with skip_invalid, retain distinct spellings of equal objects and "
    "handle unhashable choices.",
    "Add Choice.convert_prefix(value, ctx=None). Exact matches always win. Otherwise accept a nonempty prefix "
    "if it identifies one distinct normalized spelling, returning the first original. Raise BadParameter for "
    "unknown, empty unmatched or ambiguous prefixes. Keep ordinary convert strict.",
    "Add keyword-only min_length=1 to Choice.convert_prefix. Require the normalized prefix to meet this length "
    "only for non-exact matches. Reject nonpositive integers with ValueError and non-integers including bool "
    "with TypeError. Preserve the default rules.",
    "Fix Choice.shell_complete to use the same prefix matching and display strings as completion_values. "
    "Enum names must be usable CLI tokens. Respect context normalization and Unicode casefolding while "
    "retaining original spelling, order, duplicates and CompletionItem objects.",
    "Add an optional keyword-only completion_limit=None to the Choice constructor. Limit shell_complete results "
    "only. Allow zero, reject negative integers with ValueError and non-integers including bool with TypeError "
    "at construction. Preserve positional case_sensitive and the existing to_info_dict output.",
    "Add keyword-only unique_completions=False to the Choice constructor. Enable normalized deduplication of "
    "shell suggestions before applying completion_limit. Keep the first original display spelling, allow "
    "context-dependent collisions and leave accepted_values, conversion and to_info_dict defaults unchanged.",
]


class Colour(enum.Enum):
    SKY_BLUE = 1
    SKY_GREEN = 2
    RED = 3


def _context():
    import click

    return click.Context(click.Command("paint"), token_normalize_func=lambda s: s.replace("_", "-"))


def _suggestions(choice, prefix):
    import click

    items = choice.shell_complete(_context(), click.Option(["--item"]), prefix)
    return [item.value for item in items]


def test_step01_accepted_values():
    import click

    choice = click.Choice(Colour, case_sensitive=False)
    assert choice.accepted_values(_context()) == ("sky-blue", "sky-green", "red")
    assert choice.accepted_values() == ("sky_blue", "sky_green", "red")
    assert click.Choice(["A", "A"]).accepted_values() == ("A", "A")
    assert click.Choice([]).accepted_values() == ()


def test_step02_equal_and_unhashable_choices():
    import click

    choice = click.Choice([1, True])
    assert choice.convert("1", None, None) is choice.choices[0]
    assert choice.convert("True", None, None) is True
    one, two = ["RED"], ["red"]
    assert click.Choice([one, two], False).convert("['red']", None, None) is one


def test_step03_unique_normalized_values():
    import click
    import pytest

    choice = click.Choice(["B_C", "A", "b-c", "a"], False)
    assert choice.accepted_values(_context(), unique=True) == ("b-c", "a")
    assert choice.accepted_values(unique=True) == ("b_c", "a", "b-c")
    with pytest.raises(TypeError):
        choice.accepted_values(None, True)


def test_step04_duplicate_values():
    import click

    choice = click.Choice(["B_C", "A", "a", "d", "b-c", "A"], False)
    assert choice.duplicate_values(_context()) == ("b-c", "a")
    assert choice.duplicate_values() == ("a",)
    assert click.Choice([1, True]).duplicate_values() == ()


def test_step05_opt_in_validation():
    import click
    import pytest

    choice = click.Choice(["BLUE", "RED", "red", "blue"], False)
    with pytest.raises(ValueError) as exc:
        choice.require_unique()
    text = str(exc.value)
    assert text.index("blue") < text.index("red")
    assert choice.convert("red", None, None) == "RED"
    assert click.Choice(["A", "a"]).require_unique() is None


def test_step06_all_exact_matches():
    import click

    a, b = ["A_B"], ["a-b"]
    choice = click.Choice([a, b, ["a-b-c"]], False)
    matches = choice.resolve_all("['a-b']", _context())
    assert isinstance(matches, tuple) and len(matches) == 2
    assert matches[0] is a and matches[1] is b
    assert choice.resolve_all("absent") == ()


def test_step07_visible_and_hidden_metavars():
    import click

    ctx = _context()
    choice = click.Choice([1, True])
    assert choice.get_metavar(click.Option(["--item"]), ctx) == "[1|True]"
    hidden = click.Option(["--item"], show_choices=False)
    assert choice.get_metavar(hidden, ctx) == "[INTEGER|BOOLEAN]"
    arg = click.Argument(["item"], required=True)
    assert click.Choice([["A_B"], ["C"]], False).get_metavar(arg, ctx) == "{['a-b']|['c']}"


def test_step08_prefix_matching():
    import click

    choice = click.Choice(Colour, False)
    assert choice.matching_choices("SKY-", _context()) == (Colour.SKY_BLUE, Colour.SKY_GREEN)
    assert choice.matching_choices("SKY-") == ()
    assert choice.matching_choices("") == tuple(Colour)
    assert click.Choice(["a", "a", "ab"]).matching_choices("a") == ("a", "a", "ab")


def test_step09_unique_prefix_matches():
    import click

    first, second, third = ["A_B"], ["a-b"], ["A-C"]
    choice = click.Choice([first, second, third], False)
    items = choice.matching_choices("['a", _context(), unique=True)
    assert items == (first, third) and items[0] is first
    assert choice.matching_choices("['a", _context()) == (first, second, third)


def test_step10_limit_prefix_matches():
    import click
    import pytest

    choice = click.Choice(["b", "A", "a", "ab", "ac"], False)
    assert choice.matching_choices("a", unique=True, limit=2) == ("A", "ab")
    assert choice.matching_choices("a", limit=0) == ()
    assert choice.matching_choices("a", limit=None) == ("A", "a", "ab", "ac")
    for value, error in [(-1, ValueError), (True, TypeError), (1.25, TypeError)]:
        with pytest.raises(error):
            choice.matching_choices("", limit=value)


def test_step11_completion_display_strings():
    import click

    choice = click.Choice([Colour.SKY_BLUE, "sky-blue", "Sky_Brown", 42], False)
    assert choice.completion_values("Sky-", _context(), unique=True) == ("SKY_BLUE", "Sky_Brown")
    assert choice.completion_values("sky-", _context(), limit=1) == ("SKY_BLUE",)
    assert choice.completion_values("4") == ("42",)


def test_step12_missing_and_invalid_messages():
    import click
    import pytest

    choice = click.Choice([1, True, ["A_B"]], False)
    ctx = _context()
    param = click.Option(["--item"])
    missing = choice.get_missing_message(param, ctx)
    assert missing.index("1") < missing.index("true") < missing.index("['a-b']")
    message = choice.get_invalid_choice_message("bad", ctx)
    assert message.index("'1'") < message.index("'true'") < message.index("['a-b']")
    with pytest.raises(click.BadParameter):
        choice.convert("unrecognized", param, ctx)


def test_step13_convert_stream():
    import click
    import pytest

    choice = click.Choice(Colour, False)
    values = (v for v in ("red", "sky-blue", "RED"))
    assert choice.convert_many(values, _context()) == (Colour.RED, Colour.SKY_BLUE, Colour.RED)
    assert choice.convert_many([]) == ()
    with pytest.raises(click.BadParameter):
        choice.convert_many(["red", "blue"])


def test_step14_skip_invalid_entries():
    import click
    import pytest

    class Guarded(click.Choice):
        def convert(self, value, param, ctx):
            if value == "stop":
                raise RuntimeError("interrupted")
            return super().convert(value, param, ctx)

    choice = Guarded(["red", "blue"])
    assert choice.convert_many(["blue", "bad", "red"], skip_invalid=True) == ("blue", "red")
    with pytest.raises(RuntimeError):
        choice.convert_many(["bad", "stop"], skip_invalid=True)


def test_step15_unique_conversions():
    import click

    first = ["A_B"]
    choice = click.Choice([first, 1, True], False)
    values = ["['a-b']", "bad", "1", "True", "1", "['A_B']"]
    items = choice.convert_many(values, _context(), skip_invalid=True, unique=True)
    assert len(items) == 3 and items[0] is first and items[1] is choice.choices[1] and items[2] is True


def test_step16_unambiguous_prefix():
    import click
    import pytest

    choice = click.Choice(["A", "AB", "Blue", "blue"], False)
    assert choice.convert_prefix("a") == "A"
    assert choice.convert_prefix("bl") == "Blue"
    for prefix in ["", "unknown"]:
        with pytest.raises(click.BadParameter):
            choice.convert_prefix(prefix)
    with pytest.raises(click.BadParameter):
        click.Choice(Colour, False).convert_prefix("sky-", _context())
    with pytest.raises(click.BadParameter):
        choice.convert("bl", None, None)


def test_step17_minimum_prefix_length():
    import click
    import pytest

    choice = click.Choice(["A", "Blue"], False)
    assert choice.convert_prefix("a", min_length=3) == "A"
    assert choice.convert_prefix("bl", min_length=2) == "Blue"
    with pytest.raises(click.BadParameter):
        choice.convert_prefix("b", min_length=2)
    for value, error in [(0, ValueError), (True, TypeError), ("2", TypeError)]:
        with pytest.raises(error):
            choice.convert_prefix("bl", min_length=value)


def test_step18_shell_tokens_match_conversion():
    import click

    choice = click.Choice(Colour, False)
    assert _suggestions(choice, "sky-") == ["SKY_BLUE", "SKY_GREEN"]
    assert all(choice.convert(v, None, _context()) in Colour for v in _suggestions(choice, ""))
    assert _suggestions(click.Choice(["Straße", "STRASSE"], False), "strass") == ["Straße", "STRASSE"]


def test_step19_completion_limit():
    import click
    import pytest

    choice = click.Choice(["Blue", "Black", "B"], False, completion_limit=2)
    assert _suggestions(choice, "b") == ["Blue", "Black"]
    assert choice.completion_values("b") == ("Blue", "Black", "B")
    assert _suggestions(click.Choice(["a"], completion_limit=0), "") == []
    for value, error in [(-1, ValueError), (True, TypeError), ("2", TypeError)]:
        with pytest.raises(error):
            click.Choice([], completion_limit=value)


def test_step20_deduplicated_shell_suggestions():
    import click

    labels = ["Sky_Blue", "sky-blue", "SKY_Brown", "sky_red"]
    choice = click.Choice(labels, False, completion_limit=2, unique_completions=True)
    assert _suggestions(choice, "sky-") == ["Sky_Blue", "SKY_Brown"]
    assert choice.accepted_values(_context()) == ("sky-blue", "sky-blue", "sky-brown", "sky-red")
    assert choice.convert("sky-blue", None, _context()) == "Sky_Blue"
    assert choice.to_info_dict() == click.Choice(labels, False).to_info_dict()
