"""The second workstream on packaging 25.0. Each body is one isolated cumulative check."""

FIRST = "version"
SECOND = "specifiers"
FOCUS = ("Version group_releases valid_versions latest_per_series release_labels _parse_letter_version",
         "SpecifierSet Specifier matching_versions partition_versions")
IMPORTS = """import pytest
from packaging.version import Version, InvalidVersion
from packaging.specifiers import Specifier, SpecifierSet
from packaging import version as mod
"""

CASES = [
    ("feature", "Add Version.release_prefix(size) returning the first size release numbers in a tuple. "
     "Stop at available components. Negative raises ValueError, bool and other non-integers TypeError.", """
v = Version("1!2.4rc1")
assert v.release_prefix(0) == () and v.release_prefix(5) == (2, 4)
with pytest.raises(TypeError): v.release_prefix(False)
with pytest.raises(ValueError): v.release_prefix(-1)
"""),
    ("fix", "Fix Version accepting Unicode lookalikes in local identifiers such as 1+K. Reject non-ASCII "
     "locals via InvalidVersion, while preserving uppercase ASCII and surrounding Unicode whitespace.", """
for text in ["1+K", "1+ſ", "1+İ", "1+ı"]:
    with pytest.raises(InvalidVersion): Version(text)
assert str(Version("\u2002V1+Kit_2\u2002")) == "1+kit.2"
"""),
    ("change", "Add keyword-only pad=False to release_prefix. If true right-pad the tuple with zeros "
     "to exactly size, without changing the original version.", """
v = Version("8.0.post1")
assert v.release_prefix(4, pad=True) == (8, 0, 0, 0)
assert v.release_prefix(1, pad=True) == (8,) and v.release == (8, 0)
"""),
    ("feature", "Implement Version.same_release(other) for a version or string. Compare epoch and "
     "release with trailing zeros ignored. Ignore prerelease, development, post and local segments.", """
v = Version("3!1.2rc2+ci")
assert v.same_release("3!1.2.0.post2") and not v.same_release(Version("1.2"))
assert not v.same_release("3!1.3")
with pytest.raises(InvalidVersion): v.same_release("bad")
"""),
    ("change", "Give same_release keyword-only ignore_epoch=False. When true compare only the normalized "
     "release numbers. Do not change equality or hash behavior.", """
v = Version("4!0.0")
assert v.same_release("0", ignore_epoch=True)
assert v.same_release(Version("3!0.post2"), ignore_epoch=True)
assert not v.same_release("0") and v != Version("0")
"""),
    ("feature", "Add module function group_releases(values, size). Parse strings and retain Version "
     "instances. Group by release_prefix(size) into a dict of tuples of Versions in input order.", """
v = Version("1.2")
out = mod.group_releases(iter([v, "2", "1.8", "1.2"]), 1)
assert list(out) == [(1,), (2,)] and out[(1,)][0] is v
assert out[(1,)] == (v, Version("1.8"), v)
"""),
    ("fix", "Fix _parse_letter_version(None, 0) losing an explicitly supplied numeric zero. The helper "
     "accepts integer or string post numbers. Preserve the absent None case.", """
assert mod._parse_letter_version(None, 0) == ("post", 0)
assert mod._parse_letter_version(None, "0") == ("post", 0)
assert mod._parse_letter_version(None, None) is None
"""),
    ("change", "Give group_releases keyword-only pad=False. Forward that option to release_prefix. "
     "Keep short keys distinct by default.", """
assert list(mod.group_releases(["3", "3.0"], 2)) == [(3,), (3, 0)]
assert list(mod.group_releases(["3", "3.0"], 2, pad=True)) == [(3, 0)]
"""),
    ("feature", "Add module function valid_versions(values) returning a tuple of Versions parsed in order, "
     "keeping existing Version instances. Skip InvalidVersion only and preserve duplicates.", """
v = Version("1.4")
got = mod.valid_versions(iter([v, "bad", "1.4", "2a"]))
assert got == (v, v, Version("2a0")) and got[0] is v
with pytest.raises(TypeError): mod.valid_versions([None])
"""),
    ("change", "Give valid_versions keyword-only unique=False, retaining the first equal Version object "
     "when enabled. Preserve order and distinctions between local versions.", """
v = Version("1")
got = mod.valid_versions([v, "1.0", "1+x", "broken", "1+X"], unique=True)
assert got == (v, Version("1+x")) and got[0] is v
"""),
    ("feature", "Implement module function latest_per_series(values, size) mapping each release_prefix "
     "to the largest valid Version. Preserve first key order and first object on ties. Skip invalid strings.", """
v = Version("1.7")
got = mod.latest_per_series(iter(["2", "bad", v, "1.7.0", "2.4"]), 1)
assert list(got) == [(2,), (1,)] and got[(2,)] == Version("2.4") and got[(1,)] is v
"""),
    ("fix", "Ensure Version translates the interpreter's decimal conversion failure on an overlong numeric "
     "release component to InvalidVersion. Do not alter the process digit limit.", """
import sys
limit = sys.get_int_max_str_digits()
assert limit > 0
with pytest.raises(InvalidVersion): Version("2." + "9" * (limit + 1))
assert sys.get_int_max_str_digits() == limit
"""),
    ("change", "Extend latest_per_series with keyword-only include_prereleases=True. When false skip "
     "all prerelease and dev releases before grouping, including series without any finals.", """
values = ["1", "1.3rc1", "2.dev1", "3.post1"]
assert mod.latest_per_series(values, 1)[(1,)] == Version("1.3rc1")
assert mod.latest_per_series(values, 1, include_prereleases=False) == {(1,):Version("1"), (3,):Version("3.post1")}
"""),
    ("feature", "Add module function release_labels(values, size) returning a tuple of dotted strings "
     "from release_prefix on each valid version. Preserve duplicates and order, ignoring invalid strings.", """
assert mod.release_labels(iter(["3!1.2", "1.2a1", "bad", "4"]), 2) == ("1.2", "1.2", "4")
assert mod.release_labels(["1"], 0) == ("",)
"""),
    ("change", "Add keyword-only pad=False and unique=False to release_labels. Apply padding via "
     "release_prefix before deduplicating the displayed labels in order.", """
assert mod.release_labels(["1", "1.0", "3.4"], 2, pad=True, unique=True) == ("1.0", "3.4")
assert mod.release_labels(["1", "1.0"], 2, unique=True) == ("1", "1.0")
"""),
    ("feature", "Implement Version.bump_release(index) with zero-based integer index. Extend missing "
     "components with zero, increment the indexed component, zero out later ones. Return a new Version "
     "preserving epoch but dropping all suffixes. Reject negative with ValueError and bool with TypeError.", """
v = Version("2!1.2.3rc1+foo")
assert str(v.bump_release(1)) == "2!1.3.0"
assert str(v.bump_release(3)) == "2!1.2.3.1" and str(v) == "2!1.2.3rc1+foo"
with pytest.raises(TypeError): v.bump_release(True)
with pytest.raises(ValueError): v.bump_release(-1)
"""),
    ("change", "Give bump_release keyword-only trim=False. When true, drop all components after the "
     "incremented one. Preserve epoch and default precision.", """
v = Version("2!1.2.3")
assert str(v.bump_release(0, trim=True)) == "2!2"
assert str(v.bump_release(0)) == "2!2.0.0"
"""),
    ("change", "Add keyword-only pad=False to latest_per_series. Apply it to the key, combine "
     "short releases with equal padded keys, preserve first object on ties.", """
v = Version("3")
got = mod.latest_per_series([v, "3.0", "3.1"], 2, pad=True)
assert list(got) == [(3,0), (3,1)] and got[(3,0)] is v
"""),
    ("feature", "Add SpecifierSet.matching_versions(values) returning a tuple of parsed Versions passing "
     "self.contains, preserving order, identity of existing Versions and repeats. Invalid strings raise.", """
v = Version("2")
out = SpecifierSet(">=2").matching_versions(iter(["1", v, "2.0", "3"]))
assert out == (v, v, Version("3")) and out[0] is v
with pytest.raises(InvalidVersion): SpecifierSet().matching_versions(["x"])
"""),
    ("change", "Give matching_versions keyword-only unique=False. If enabled retain only the first "
     "Version per equal value after filtering, preserving order and identity.", """
v = Version("2")
out = SpecifierSet("!=4").matching_versions([v, "2.0", "4", "2+abc"], unique=True)
assert out == (v, Version("2+abc")) and out[0] is v
"""),
    ("fix", "Fix Specifier.prereleases raising InvalidVersion for the arbitrary equality escape hatch "
     "===legacy. Infer False when its literal cannot be parsed. Preserve explicit overrides and valid rc versions.", """
assert Specifier("===legacy").prereleases is False
assert Specifier("===legacy", prereleases=True).prereleases is True
assert Specifier("===2rc1").prereleases is True
"""),
    ("change", "Add keyword-only skip_invalid=False to matching_versions. If enabled ignore only "
     "InvalidVersion, even when unique=True. Keep unrelated exceptions.", """
s = SpecifierSet(">=2")
assert s.matching_versions(["bad", "2", "2.0"], unique=True, skip_invalid=True) == (Version("2"),)
with pytest.raises(TypeError): s.matching_versions([None], skip_invalid=True)
"""),
    ("feature", "Implement SpecifierSet.group_matches(values, size), using matching_versions and "
     "packaging.version.group_releases to group the matching versions. Support generators.", """
s = SpecifierSet(">=2")
assert s.group_matches(iter(["1", "2", "2.3"]), 1) == {(2,):(Version("2"), Version("2.3"))}
"""),
    ("change", "Give group_matches keyword-only pad=False and unique=False, passed to the appropriate "
     "helpers. Preserve the original Version when deduplicating.", """
v = Version("3")
got = SpecifierSet().group_matches([v, "3.0"], 2, pad=True, unique=True)
assert list(got) == [(3,0)] and got[(3,0)] == (v,) and got[(3,0)][0] is v
"""),
    ("feature", "Add SpecifierSet.highest_match(values) returning the largest matching Version, the "
     "first one on ties or None when absent. Use matching_versions.", """
v = Version("2")
s = SpecifierSet("<3")
assert s.highest_match(iter(["1", v, "2.0", "3"])) is v
assert s.highest_match(["3"]) is None
"""),
    ("fix", "Fix SpecifierSet accepting non-Specifier members in its iterable constructor and then "
     "failing later in contains. Raise TypeError on invalid members at construction. Keep strings as a "
     "top-level spec and support valid generators in one pass.", """
with pytest.raises(TypeError): SpecifierSet(iter([Specifier(">=1"), "!=2"]))
assert str(SpecifierSet(iter([Specifier(">=1")]))) == ">=1"
assert SpecifierSet(">=1").contains("1")
"""),
    ("feature", "Implement SpecifierSet.lowest_match(values) using matching_versions, returning the first "
     "minimum Version by identity or None if no matches.", """
s = SpecifierSet(">=2")
v = Version("2.0")
assert s.lowest_match(iter(["1", "3", v, "2"])) is v and s.lowest_match([]) is None
"""),
    ("change", "Add keyword-only limit=None to matching_versions. Cap after filtering and deduplication. "
     "Validate before iteration. Negative raises ValueError. Non-integers including bool raise TypeError.", """
s = SpecifierSet(">=2")
assert s.matching_versions(["1","2","2.0","3","4"], unique=True, limit=2) == (Version("2"), Version("3"))
assert s.matching_versions(["2"], limit=0) == ()
with pytest.raises(TypeError): s.matching_versions([], limit=True)
with pytest.raises(ValueError): s.matching_versions([], limit=-1)
"""),
    ("feature", "Add SpecifierSet.partition_versions(values) returning (accepted, rejected) tuples of "
     "parsed Versions in input order by self.contains. Preserve duplicates and identity. Fail on invalid strings.", """
s = SpecifierSet(">=2")
v = Version("1")
ok, bad = s.partition_versions(iter([v, "3", "1"]))
assert ok == (Version("3"),) and bad == (v, v) and bad[0] is v
with pytest.raises(InvalidVersion): s.partition_versions(["bad"])
"""),
    ("fix", "Fix arbitrary === equality and hash semantics. Distinguish ===1.0 from ===1.0.0 since the "
     "literal match differs. Treat arbitrary spellings differing only by ASCII case as equal. Preserve == normalization.", """
assert Specifier("===1.0") != Specifier("===1.0.0")
assert len({Specifier("===1.0"), Specifier("===1.0.0")}) == 2
assert len({Specifier("===Foo"), Specifier("===foo")}) == 1
assert Specifier("==1.0") == Specifier("==1.0.0")
"""),
    ("change", "Give partition_versions keyword-only skip_invalid=False. When true drop malformed "
     "versions from both outputs, keeping other errors visible.", """
s = SpecifierSet("<2")
assert s.partition_versions(["bad", "2", "1"], skip_invalid=True) == ((Version("1"),), (Version("2"),))
with pytest.raises(TypeError): s.partition_versions([None], skip_invalid=True)
"""),
    ("change", "Add keyword-only prereleases=None to matching_versions and partition_versions. Forward "
     "to contains. Explicit True and False must override the default set policy.", """
s = SpecifierSet(">=1")
assert s.matching_versions(["2a1"], prereleases=True) == (Version("2a1"),)
assert s.partition_versions(["2a1"], prereleases=False) == ((), (Version("2a1"),))
"""),
    ("feature", "Add SpecifierSet.series_heads(values, size) using matching_versions then "
     "packaging.version.latest_per_series. Return a dict mapping each release prefix to its highest match.", """
s = SpecifierSet("<3")
assert s.series_heads(iter(["1","1.4","2","3"]), 1) == {(1,):Version("1.4"),(2,):Version("2")}
"""),
    ("change", "Extend series_heads with keyword-only pad=False, skip_invalid=False and prereleases=None. "
     "Delegate filtering and padding to the existing helpers.", """
s = SpecifierSet(">=1")
got = s.series_heads(["1", "bad", "1.0.1", "2a1"], 2, pad=True, skip_invalid=True, prereleases=True)
assert got == {(1,0):Version("1.0.1"), (2,0):Version("2a1")}
"""),
    ("feature", "Add SpecifierSet.match_labels(values, size) returning the tuple of release_labels "
     "for matching_versions. Retain duplicates and respect existing validation.", """
s = SpecifierSet(">=2")
assert s.match_labels(["1", "2.7", "2.7.1", "3"], 2) == ("2.7", "2.7", "3")
"""),
    ("change", "Add keyword-only pad=False, unique=False and skip_invalid=False to match_labels. "
     "Deduplicate displayed labels only after padding, while supporting one-shot inputs.", """
s = SpecifierSet(">=1")
assert s.match_labels(iter(["1", "1.0.8", "bad", "3"]), 2, pad=True, unique=True, skip_invalid=True) == ("1.0", "3.0")
"""),
]
