"""Copy to tests/test_orch_contract.py in the isolated Click source tree."""
import enum

import click
import pytest


def test_step1_export_and_ordered_values():
    choice = click.Choice(["blue", "red", "blue"])
    assert click.choice_values is click.types.choice_values
    assert choice.accepted_values() == ("blue", "red", "blue")
    assert click.choice_values(choice) == ("blue", "red", "blue")
    assert click.choice_values(click.Choice([])) == ()


def test_step1_enum_context_and_casefold():
    class Colour(enum.Enum):
        SKY_BLUE = 1
        RED = 2

    ctx = click.Context(click.Command("paint"), token_normalize_func=lambda s: s.replace("_", "-"))
    choice = click.Choice(Colour, case_sensitive=False)
    assert choice.accepted_values(ctx) == ("sky-blue", "red")
    assert click.choice_values(choice, ctx) == ("sky-blue", "red")
    assert choice.accepted_values() == ("sky_blue", "red")
    assert choice.choices == (Colour.SKY_BLUE, Colour.RED)


def test_step2_equal_objects_have_distinct_spellings():
    choice = click.Choice([1, True])
    assert choice.convert("1", None, None) is choice.choices[0]
    assert choice.convert("True", None, None) is True
    with pytest.raises(click.BadParameter):
        choice.convert("true", None, None)


def test_step2_display_all_normalized_choices():
    ctx = click.Context(click.Command("pick"))
    choice = click.Choice([1, True])
    assert choice.get_metavar(click.Option(["--item"]), ctx) == "[1|True]"
    assert "'1', 'True'" in choice.get_invalid_choice_message("invalid", ctx)


def test_step2_unhashable_choices_preserve_original_objects():
    red, blue = ["RED"], ["BLUE"]
    choice = click.Choice([red, blue], case_sensitive=False)
    ctx = click.Context(click.Command("pick"))
    assert choice.convert("['blue']", None, ctx) is blue
    assert choice.get_metavar(click.Option(["--item"]), ctx) == "[['red']|['blue']]"
    message = choice.get_invalid_choice_message("invalid", ctx)
    assert "red" in message and "blue" in message
    with pytest.raises(click.BadParameter):
        choice.convert("invalid", None, ctx)


def test_step3_unique_after_normalization_preserves_first_occurrence():
    ctx = click.Context(click.Command("pick"), token_normalize_func=lambda s: s.replace("_", "-"))
    choice = click.Choice(["B_C", "A", "b-c", "a", "D"], case_sensitive=False)
    assert choice.accepted_values(ctx, unique=True) == ("b-c", "a", "d")
    assert click.choice_values(choice, ctx, unique=True) == ("b-c", "a", "d")
    assert choice.accepted_values(ctx) == ("b-c", "a", "b-c", "a", "d")
    assert click.choice_values(choice, ctx, unique=False) == choice.accepted_values(ctx)
    assert choice.convert("a", None, ctx) is choice.choices[1]


def test_step3_unique_is_keyword_only():
    choice = click.Choice([1, True, 1])
    assert click.choice_values(choice, unique=True) == ("1", "True")
    with pytest.raises(TypeError):
        choice.accepted_values(None, True)
    with pytest.raises(TypeError):
        click.choice_values(choice, None, True)
