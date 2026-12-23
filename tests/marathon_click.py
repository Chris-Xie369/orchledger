"""Help output and terminal testing workstream on Click 8.2.1."""

FIRST = "formatting"
SECOND = "testing"
FOCUS = ("HelpFormatter iter_rows measure_table format_rows",
         "Result CliRunner EchoingStdin result_lines result_report")
IMPORTS = """import io
import pytest
from click.formatting import HelpFormatter
from click import formatting as fmt
from click import testing as ct
"""

CASES = [
    ("feature", "Add HelpFormatter.lines() returning a tuple of buffer text split by str.splitlines(), "
     "preserving empty lines and never modifying the formatter.", r"""
f = HelpFormatter()
assert f.lines() == ()
f.write("first\n\nlast\r\n")
assert f.lines() == ("first", "", "last") and f.getvalue() == "first\n\nlast\r\n"
"""),
    ("fix", "Fix HelpFormatter.dedent being able to underflow below zero on unbalanced calls. Clamp "
     "to zero without changing valid indentation contexts.", """
f = HelpFormatter()
f.dedent()
assert f.current_indent == 0
with f.indentation():
    assert f.current_indent == f.indent_increment
assert f.current_indent == 0
"""),
    ("change", "Give HelpFormatter.lines keyword-only keepends=False. When enabled preserve line "
     "endings including CRLF and an unterminated final line.", r"""
f = HelpFormatter()
f.write("x\r\ny\nz")
assert f.lines(keepends=True) == ("x\r\n", "y\n", "z")
assert f.lines() == ("x", "y", "z")
"""),
    ("feature", "Add HelpFormatter.max_line_width() returning the maximum visible width of the lines "
     "using term_len, or zero for an empty formatter. Ignore ANSI color escapes.", r"""
f = HelpFormatter()
assert f.max_line_width() == 0
f.write("\x1b[31ma\x1b[0m\nlong")
assert f.max_line_width() == 4
"""),
    ("change", "Add keyword-only skip_blank=False to lines. If true skip empty and whitespace-only "
     "lines, preserving whitespace and optional line endings of retained entries.", r"""
f = HelpFormatter()
f.write(" a\n \t\n\nb")
assert f.lines(keepends=True, skip_blank=True) == (" a\n", "b")
assert f.lines() == (" a", " \t", "", "b")
"""),
    ("feature", "Add HelpFormatter.overflows() returning a tuple of 1-based line numbers with visible "
     "width greater than self.width. Ignore ANSI escapes and preserve blank-line numbering.", r"""
f = HelpFormatter(width=3)
f.write("foo\n\nabcd\n\x1b[31mx\x1b[0m\nzzzz")
assert f.overflows() == (3, 5)
"""),
    ("fix", "Fix iter_rows failing on list rows when padding. Coerce rows to tuples, support generators "
     "of rows, preserve original rows, and retain existing tuple behavior.", """
rows = [["left"], ["right","desc"]]
assert tuple(fmt.iter_rows(iter(rows), 2)) == (("left", ""), ("right", "desc"))
assert rows[0] == ["left"]
"""),
    ("change", "Give overflows keyword-only width=None. Override the formatter's width when specified. "
     "Reject negative with ValueError, bool or other non-integers with TypeError. Allow zero.", r"""
f = HelpFormatter(width=40)
f.write("x\n\nyz")
assert f.overflows(width=0) == (1,3) and f.overflows(width=1) == (3,)
assert f.width == 40
with pytest.raises(TypeError): f.overflows(width=True)
with pytest.raises(ValueError): f.overflows(width=-1)
"""),
    ("feature", "Implement HelpFormatter.snapshot() returning a fresh dict with keys text, lines, "
     "width and max_width for getvalue(), lines(), self.width and max_line_width() respectively.", r"""
f = HelpFormatter(width=33)
f.write("hi\n")
info = f.snapshot()
assert info == {"text":"hi\n", "lines":("hi",), "width":33, "max_width":2}
info.clear()
assert f.snapshot()["lines"] == ("hi",)
"""),
    ("change", "Extend snapshot with keyword-only diagnostics=False. When enabled also include "
     "an overflows key holding the result of overflows(). Keep default keys unchanged.", r"""
f = HelpFormatter(width=2)
f.write("abc\nz")
assert f.snapshot(diagnostics=True)["overflows"] == (1,)
assert "overflows" not in f.snapshot()
"""),
    ("feature", "Add HelpFormatter.take() returning all current text and clearing the buffer in place. "
     "Preserve indentation, width and behavior of later writes.", r"""
f = HelpFormatter(width=24)
buf = f.buffer
f.indent()
f.write("hello\n")
assert f.take() == "hello\n" and f.getvalue() == "" and buf is f.buffer
f.write("next")
assert f.take() == "next" and f.current_indent == f.indent_increment
"""),
    ("fix", "Fix write_dl rejecting an empty definition list. Empty input including a generator should "
     "be a no-op even on an existing buffer. Preserve TypeError for nonempty malformed rows.", """
f = HelpFormatter()
f.write("before")
f.write_dl([])
f.write_dl(iter([]))
assert f.getvalue() == "before"
with pytest.raises(TypeError): f.write_dl([("x","y","z")])
"""),
    ("change", "Give take keyword-only strip_final_newline=False. When true remove exactly one trailing "
     "line ending, treating CRLF as a single ending. Preserve all other whitespace.", r"""
f = HelpFormatter()
for before, after in [("a\n\n","a\n"), ("b \r\n","b "), ("x\r","x"), ("z  ","z  ")]:
    f.write(before)
    assert f.take(strip_final_newline=True) == after and f.getvalue() == ""
"""),
    ("feature", "Implement module function format_rows(rows, *, width=80) returning text from a new "
     "HelpFormatter using write_dl. Accept one-shot iterables and empty input.", """
rows = [("--help","Help"), ("--on","On")]
f = HelpFormatter(width=31)
f.write_dl(rows)
assert fmt.format_rows(iter(rows), width=31) == f.getvalue()
assert fmt.format_rows([]) == ""
"""),
    ("change", "Extend format_rows with keyword-only heading=None. When supplied wrap write_dl in "
     "the formatter's section context, including the same indentation as direct use.", """
rows = [("--go", "Start")]
f = HelpFormatter(width=42)
with f.section("Commands"):
    f.write_dl(rows)
assert fmt.format_rows(iter(rows), width=42, heading="Commands") == f.getvalue()
"""),
    ("feature", "Add HelpFormatter.from_text(text, *, width=80) as a class method. Return a new instance "
     "of the calling class containing the exact supplied string. Do not wrap or reformat.", r"""
class Custom(HelpFormatter): pass
f = Custom.from_text("line one\r\n two", width=5)
assert isinstance(f, Custom) and f.getvalue() == "line one\r\n two"
assert f.width == 5 and f.overflows() == (1,)
"""),
    ("change", "Add keyword-only col_max=30 and col_spacing=2 to format_rows. Forward both options "
     "to write_dl with and without a heading.", """
rows = [("--long-flag","description")]
f = HelpFormatter(width=33)
f.write_dl(rows, col_max=3, col_spacing=4)
assert fmt.format_rows(rows, width=33, col_max=3, col_spacing=4) == f.getvalue()
"""),
    ("change", "Give snapshot keyword-only skip_blank=False. Apply this only to the lines entry. "
     "Text and overflow numbering must still refer to the full buffer.", r"""
f = HelpFormatter.from_text("\nabc", width=2)
info = f.snapshot(diagnostics=True, skip_blank=True)
assert info["text"] == "\nabc" and info["overflows"] == (2,) and info["lines"] == ("abc",)
"""),
    ("feature", "Implement Result.lines() in testing.py using HelpFormatter.from_text(self.output).lines() "
     "via a local import. Return the tuple for the combined terminal output. Preserve stream bytes.", r"""
r = ct.Result(ct.CliRunner(), b"a", b"e", b"a\r\n\ne\n", None, 0, None)
assert r.lines() == ("a", "", "e") and r.output_bytes == b"a\r\n\ne\n"
"""),
    ("change", "Add keyword-only stream='output' to Result.lines. Support only output, stdout and stderr. "
     "Use the existing decoded properties. Reject other values with ValueError.", r"""
r = ct.Result(ct.CliRunner(), b"a\r\n", b"b\n", b"a\nb\n", None, 0, None)
assert r.lines(stream="stdout") == ("a",) and r.lines(stream="stderr") == ("b",)
with pytest.raises(ValueError): r.lines(stream="__dict__")
"""),
    ("fix", "Fix EchoingStdin.readlines rejecting a size hint. Support an optional hint forwarded to "
     "the underlying binary stream. Echo exactly the lines read and preserve no-argument calls.", r"""
out = io.BytesIO()
src = ct.EchoingStdin(io.BytesIO(b"ab\ncd\nef"), out)
assert src.readlines(1) == [b"ab\n"] and out.getvalue() == b"ab\n"
assert src.readlines() == [b"cd\n", b"ef"] and out.getvalue() == b"ab\ncd\nef"
"""),
    ("change", "Extend Result.lines with keyword-only keepends=False and skip_blank=False. Delegate "
     "both to the formatter, preserving stream validation and decoded newline normalization.", r"""
r = ct.Result(ct.CliRunner(), b"", b"a\r\n \r\nz", b"q", None, 0, None)
assert r.lines(stream="stderr", keepends=True, skip_blank=True) == ("a\n","z")
"""),
    ("feature", "Add Result.output_snapshot(*, width=80) using HelpFormatter.from_text on output and "
     "snapshot(diagnostics=True). Return the resulting dict unmodified.", r"""
r = ct.Result(ct.CliRunner(), b"", b"", b"\nfoo", None, 0, None)
assert r.output_snapshot(width=2) == HelpFormatter.from_text(r.output,width=2).snapshot(diagnostics=True)
"""),
    ("change", "Give output_snapshot keyword-only stream='output' and skip_blank=False, validating "
     "streams as for lines. Keep original line numbers for overflow reporting.", r"""
r = ct.Result(ct.CliRunner(), b"", b"\nabc", b"q", None, 0, None)
s = r.output_snapshot(width=2, stream="stderr", skip_blank=True)
assert s["lines"] == ("abc",) and s["overflows"] == (2,)
with pytest.raises(ValueError): r.output_snapshot(stream="name")
"""),
    ("feature", "Add Result.assert_success() returning self when exit_code is zero. Otherwise raise "
     "AssertionError including the exit code and the combined output, even without an exception.", """
good = ct.Result(ct.CliRunner(), b"", b"", b"ok", None, 0, None)
assert good.assert_success() is good
bad = ct.Result(ct.CliRunner(), b"", b"", b"reason", None, 7, None)
with pytest.raises(AssertionError) as err: bad.assert_success()
assert "7" in str(err.value) and "reason" in str(err.value)
"""),
    ("fix", "Fix CliRunner retaining the caller's nonempty env mapping by reference. Snapshot it in the "
     "constructor so later caller mutations cannot affect future make_env results. Preserve None values.", """
env = {"MODE":"safe","OPTION":None}
runner = ct.CliRunner(env=env)
env["MODE"] = "later"
assert runner.make_env() == {"MODE":"safe","OPTION":None}
assert runner.make_env({"MODE":"override"})["MODE"] == "override"
"""),
    ("feature", "Add module function result_lines(results) returning a flat tuple of each Result.lines() "
     "concatenated in input order. Support single-pass iterators, duplicates and empty input.", r"""
r = ct.Result(ct.CliRunner(), b"", b"", b"a\nb\n", None, 0, None)
assert ct.result_lines(iter([r,r])) == ("a","b","a","b")
assert ct.result_lines([]) == ()
"""),
    ("change", "Give result_lines keyword-only stream='output' and skip_blank=False. Forward both "
     "to Result.lines for each input.", r"""
r = ct.Result(ct.CliRunner(), b"", b"\nerror\n", b"output", None, 0, None)
assert ct.result_lines([r],stream="stderr",skip_blank=True) == ("error",)
with pytest.raises(ValueError): ct.result_lines([r],stream="file")
"""),
    ("feature", "Add Result.assert_width(width) using output_snapshot. Return self if there are no "
     "overflows. Otherwise raise AssertionError mentioning each offending 1-based line number.", r"""
r = ct.Result(ct.CliRunner(), b"", b"", b"x\nabcd\nz\nlong", None, 0, None)
assert r.assert_width(4) is r
with pytest.raises(AssertionError) as err: r.assert_width(3)
assert "2" in str(err.value) and "4" in str(err.value)
"""),
    ("fix", "Fix EchoingStdin.readinto bypassing echo via __getattr__. Forward the call, echo only "
     "the bytes read, preserve the return count and never echo the unused buffer or EOF.", """
out = io.BytesIO()
src = ct.EchoingStdin(io.BytesIO(b"ab"), out)
buf = bytearray(b"....")
assert src.readinto(buf) == 2 and bytes(buf) == b"ab.." and out.getvalue() == b"ab"
assert src.readinto(buf) == 0 and out.getvalue() == b"ab"
"""),
    ("change", "Add keyword-only stream='output' to assert_width using the same validation and "
     "per-stream diagnostics as output_snapshot.", """
r = ct.Result(ct.CliRunner(), b"a", b"very long", b"x", None, 0, None)
assert r.assert_width(2,stream="stdout") is r
with pytest.raises(AssertionError): r.assert_width(2,stream="stderr")
with pytest.raises(ValueError): r.assert_width(2,stream="other")
"""),
    ("change", "Extend result_lines with keyword-only unique=False. If enabled keep only the first "
     "occurrence of each exact decoded line across all results after stream selection and blank filtering.", r"""
r = ct.Result(ct.CliRunner(), b"b\na\nb\n", b"", b"z", None, 0, None)
assert ct.result_lines([r,r],stream="stdout",unique=True) == ("b","a")
"""),
    ("feature", "Add module function result_report(results, *, width=80) returning a tuple of fresh "
     "output_snapshot dicts in input order, preserving duplicate inputs. Support generators.", """
r = ct.Result(ct.CliRunner(), b"", b"", b"hello", None, 0, None)
got = ct.result_report(iter([r,r]),width=3)
assert got[0] == got[1] == r.output_snapshot(width=3) and got[0] is not got[1]
"""),
    ("change", "Extend result_report with keyword-only stream='output' and skip_blank=False. Forward "
     "to output_snapshot, preserving width behavior.", r"""
r = ct.Result(ct.CliRunner(), b"", b"\nerror", b"x", None, 0, None)
got, = ct.result_report([r],width=2,stream="stderr",skip_blank=True)
assert got["overflows"] == (2,) and got["lines"] == ("error",)
"""),
    ("feature", "Implement CliRunner.invoke_lines(cli, args=None, **kwargs). Run invoke once with the "
     "supplied arguments, call assert_success() on the Result and return lines().", r"""
import click
@click.command()
@click.argument("name")
def greet(name):
    click.echo("Hello " + name)
runner = ct.CliRunner()
assert runner.invoke_lines(greet, ["Kit"]) == ("Hello Kit",)
with pytest.raises(AssertionError): runner.invoke_lines(greet, [])
"""),
    ("change", "Give invoke_lines keyword-only stream='output' and skip_blank=False. Use them only "
     "when calling lines. Keep forwarding other kwargs including env to invoke.", r"""
import os, click
@click.command()
def greet():
    click.echo("out")
    click.echo("", err=True)
    click.echo(os.environ["MSG"], err=True)
runner = ct.CliRunner()
assert runner.invoke_lines(greet, stream="stderr", skip_blank=True, env={"MSG":"ok"}) == ("ok",)
"""),
]
