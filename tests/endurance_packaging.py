"""Versioned requirements and independent cumulative checks for packaging 25.0."""
import pytest

FOCUS = ("canonicalize_name is_normalized_name name_parts same_project canonical_names "
         "group_names name_collisions project_matches")
KINDS = ("feature fix change feature change feature fix change feature change feature fix "
         "change feature change feature change fix change change").split()
TASKS = [
    "Add name_parts(name) to packaging.utils. Return a tuple of canonical project-name components, splitting the result of canonicalize_name on hyphens. Keep the existing normalization default.",
    "Fix canonicalize_name(validate=True) accepting trailing newlines. Reject them with InvalidName. Preserve unvalidated behavior and leave is_normalized_name for a separate change.",
    "Extend name_parts with keyword-only validate=False, forwarding validation to canonicalize_name. Retain unvalidated component behavior by default.",
    "Add same_project(left, right) returning a boolean by comparing both project names after canonicalization. Use the existing normalization rules.",
    "Give same_project keyword-only validate=False. Strict mode must validate both names even when different and propagate InvalidName.",
    "Add canonical_names(names) returning an immutable tuple of canonical names in input order, preserving duplicates. Support any iterable, including a one-shot generator.",
    "Fix is_normalized_name accepting a trailing newline. Restrict it to full string matches without changing how canonicalize_name normalizes inputs.",
    "Extend canonical_names with keyword-only unique=False. When enabled remove duplicates after canonicalization, retaining first-occurrence order.",
    "Add group_names(names) returning a dict mapping canonical names to tuples of their original spellings including duplicates. Keep insertion order and support generators.",
    "Extend group_names with keyword-only distinct=False. When true keep only first occurrences of exact original spellings within each group. Keep distinct spellings of the same name.",
    "Add name_collisions(names) returning a tuple of canonical keys that have at least two DISTINCT input spellings. Keep order of first appearance of each key. Reuse group_names.",
    "Fix parse_sdist_filename accepting an empty project name. Raise InvalidSdistFilename for both supported archive extensions while preserving valid names containing dashes.",
    "Add keyword-only validate=False to canonical_names. When enabled validate every input before deduplication and propagate InvalidName, including with unique=True.",
    "Add project_matches(names, query) returning a tuple of original names canonically equal to query. Keep input order and repeated spellings and accept generators.",
    "Support keyword-only distinct=False in project_matches. When true keep only the first instance of each exact matched spelling. Preserve the default.",
    "Add keyword-only prefix=False to project_matches. When true include both the exact canonical query and descendants separated by a hyphen after normalization. Do not match partial components.",
    "Add keyword-only validate=False to both group_names and name_collisions. In strict mode validate each name and propagate InvalidName. Do not silently drop invalid names.",
    "Fix parse_wheel_filename accepting an empty project name. Raise InvalidWheelFilename when the name before the first hyphen is empty. Preserve valid wheel parsing.",
    "Support keyword-only limit=None in project_matches. Nonnegative integer limits cap the result after filtering and distinct handling. Negative raises ValueError and bool or other nonintegers raise TypeError.",
    "Extend project_matches with keyword-only validate=False. When enabled validate the query even for empty input and validate every supplied name even past a limit or if unmatched. Propagate InvalidName. Preserve other options."
]


def test_step01_parts():
    from packaging.utils import name_parts
    assert name_parts("My..pkg_ABC") == ("my", "pkg", "abc")


def test_step02_validation():
    from packaging.utils import canonicalize_name, InvalidName
    with pytest.raises(InvalidName):
        canonicalize_name("a\n", validate=True)
    assert canonicalize_name("a\n") == "a\n"


def test_step03_validate_parts():
    from packaging.utils import name_parts, InvalidName
    with pytest.raises(InvalidName):
        name_parts("_a", validate=True)
    assert name_parts("_a") == ("", "a")


def test_step04_same():
    from packaging.utils import same_project
    assert same_project("Foo.B", "fOo--b") is True
    assert same_project("Foo.B", "foo") is False


def test_step05_validate_pair():
    from packaging.utils import same_project, InvalidName
    with pytest.raises(InvalidName):
        same_project("foo", "_bad", validate=True)


def test_step06_iterable():
    from packaging.utils import canonical_names
    assert canonical_names(iter(["B.x", "a", "B_X"])) == ("b-x", "a", "b-x")


def test_step07_normalized():
    from packaging.utils import is_normalized_name
    assert not is_normalized_name("foo-bar\n") and is_normalized_name("foo-bar")


def test_step08_unique():
    from packaging.utils import canonical_names
    assert canonical_names(iter(["Z.x", "Z_X", "A"]), unique=True) == ("z-x", "a")


def test_step09_group():
    from packaging.utils import group_names
    assert list(group_names(iter(["X.b", "A", "x-b", "X.b"])).items()) == [
        ("x-b", ("X.b", "x-b", "X.b")), ("a", ("A",))]


def test_step10_distinct():
    from packaging.utils import group_names
    assert group_names(["B", "b", "B"], distinct=True) == {"b": ("B", "b")}


def test_step11_collisions():
    from packaging.utils import name_collisions
    assert name_collisions(iter(["B", "A", "a", "c", "c", "b"])) == ("b", "a")


def test_step12_no_empty_sdist():
    from packaging.utils import parse_sdist_filename, InvalidSdistFilename
    for ext in (".tar.gz", ".zip"):
        with pytest.raises(InvalidSdistFilename):
            parse_sdist_filename("-1.2" + ext)
    assert parse_sdist_filename("a-b-1.2.zip")[0] == "a-b"


def test_step13_validate_names():
    from packaging.utils import canonical_names, InvalidName
    with pytest.raises(InvalidName):
        canonical_names(["A", "!"], validate=True, unique=True)


def test_step14_match():
    from packaging.utils import project_matches
    assert project_matches(iter(["A.b", "A", "a-b", "A.b"]), "A_B") == ("A.b", "a-b", "A.b")


def test_step15_distinct_match():
    from packaging.utils import project_matches
    assert project_matches(["ABC", "abc", "ABC"], "aBc", distinct=True) == ("ABC", "abc")


def test_step16_prefix():
    from packaging.utils import project_matches
    assert project_matches(["a.B", "Ab", "A", "a_B"], "a", prefix=True) == ("a.B", "A", "a_B")


def test_step17_validate_groups():
    from packaging.utils import group_names, name_collisions, InvalidName
    for fn in (group_names, name_collisions):
        with pytest.raises(InvalidName):
            fn(["a", "B", "!"], validate=True)


def test_step18_no_empty_wheel():
    from packaging.utils import parse_wheel_filename, InvalidWheelFilename
    with pytest.raises(InvalidWheelFilename):
        parse_wheel_filename("-1-py3-none-any.whl")
    assert parse_wheel_filename("foo-1-py3-none-any.whl")[0] == "foo"


def test_step19_limit():
    from packaging.utils import project_matches
    for bad, error in ((-1, ValueError), (True, TypeError), ("x", TypeError)):
        with pytest.raises(error):
            project_matches([], "abc", limit=bad)
    assert project_matches(["a"], "a", limit=0) == ()
    assert project_matches(["a", "a", "A", "a-b"], "a", distinct=True, prefix=True, limit=2) == ("a", "A")


def test_step20_strict():
    from packaging.utils import project_matches, InvalidName
    for names, query in (([], "!"), (["a", "!"], "a")):
        with pytest.raises(InvalidName):
            project_matches(iter(names), query, validate=True, limit=1)
    assert project_matches(["a_B", "a_B", "c"], "A", prefix=True, distinct=True, validate=True) == ("a_B",)
