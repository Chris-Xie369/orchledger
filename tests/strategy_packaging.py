"""Extra milestones 21–36, appended to the original 20 Packaging checks."""

MORE_KINDS = "feature change feature fix change feature change feature change change feature fix change feature change change".split()
MORE_TASKS = [
    "Add Requirement.name_key(self) in requirements.py. Return the canonical project name using the existing "
    "utility. Do not modify the stored spelling, repr, equality or hash.",
    "Extend Requirement.name_key with keyword-only include_extras=False. If true append canonicalized, sorted, "
    "deduplicated extras in brackets separated by commas. Omit brackets when no extras are present.",
    "Add Requirement.matches_name(self, query) using canonical equality with a supplied project name. "
    "Ignore extras and specifiers, including those on self.",
    "Repair strict project validation in utils.py. Unicode case-fold lookalikes such as K, ſ, İ and ı currently "
    "match the ASCII letters. Reject all non-ASCII names in strict mode. Leave permissive behavior unchanged.",
    "Add keyword-only prefix=False to Requirement.matches_name. Also accept a full canonical component prefix "
    "of the requirement name when true. Delegate to the project_matches utility.",
    "Implement group_requirements(items) in requirements.py. Consume an iterable of Requirement objects once. "
    "Return a dict from name_key() to a tuple of original objects in input order, retaining duplicates.",
    "Extend group_requirements with keyword-only include_extras=False, forwarding to name_key.",
    "Implement requirement_names(items) in requirements.py. Return a tuple of name_key() strings from a "
    "one-shot iterable of Requirement instances in original order, including duplicates.",
    "Add keyword-only unique=False to requirement_names. Deduplicate after canonicalization when enabled. "
    "Retain order of first appearance.",
    "Extend requirement_names with keyword-only include_extras=False to match group_requirements. "
    "Include extras in the key before any deduplication.",
    "Add Requirement.name_components(self) returning immutable normalized project-name components. Use the "
    "name_parts function from utils.py. Ignore extras and all other requirement metadata.",
    "Fix parse_wheel_filename in utils.py. The build tag must start with an ASCII digit. Reject a non-ASCII "
    "digit in first position with InvalidWheelFilename. Continue accepting ASCII numbers with suffixes.",
    "Extend Requirement.matches_name with keyword-only validate=False. In strict mode validate even unmatched "
    "queries using the project_matches utility and propagate InvalidName.",
    "Add filter_requirements(items, query, *, prefix=False) in requirements.py. Return a tuple of original "
    "Requirement objects selected via matches_name. Preserve repetitions and order and support iterators.",
    "Extend filter_requirements with keyword-only unique=False. When true retain only the first result per "
    "canonical project name, regardless of extras or version constraints.",
    "Extend filter_requirements with keyword-only limit=None. Nonnegative integer limits apply after matching "
    "and optional deduplication. Reject bool and other nonintegers with TypeError, negatives with ValueError.",
]


def _samples():
    from packaging.requirements import Requirement
    return [Requirement(s) for s in ("Kit.X[PDF]>=3", "Other", "kit-x[img]", "Kit_x[PDF]>=3")]


def test_step21_requirement_key():
    obj = _samples()[0]
    before = (str(obj), repr(obj), hash(obj))
    assert obj.name_key() == "kit-x" and before == (str(obj), repr(obj), hash(obj))


def test_step22_extras():
    from packaging.requirements import Requirement
    obj = Requirement("Pkg[B_B,b.b,A]")
    assert obj.name_key(include_extras=True) == "pkg[a,b-b]"
    assert _samples()[1].name_key(include_extras=True) == "other"
    assert obj.extras == {"B_B", "b.b", "A"}


def test_step23_matches():
    obj = _samples()[0]
    assert obj.matches_name("kit__X") is True and obj.matches_name("Kit") is False


def test_step24_ascii():
    import pytest
    from packaging.utils import canonicalize_name, InvalidName
    for name in ("K", "ſ", "İ", "ı", "X.K", "X-İ"):
        with pytest.raises(InvalidName):
            canonicalize_name(name, validate=True)
    assert canonicalize_name("K") == "k" and canonicalize_name("Foo", validate=True) == "foo"


def test_step25_prefix():
    obj = _samples()[0]
    assert obj.matches_name("KIT", prefix=True) and not obj.matches_name("ki", prefix=True)


def test_step26_groups():
    from packaging.requirements import group_requirements
    a, b, c, d = items = _samples()
    groups = group_requirements(iter(items))
    assert list(groups.items()) == [("kit-x", (a, c, d)), ("other", (b,))]
    assert all(x is y for x, y in zip(groups["kit-x"], [a, c, d]))


def test_step27_group_extras():
    from packaging.requirements import group_requirements
    a, b, c, d = items = _samples()
    assert group_requirements(items, include_extras=True) == {
        "kit-x[pdf]": (a, d), "other": (b,), "kit-x[img]": (c,)}


def test_step28_names():
    from packaging.requirements import requirement_names
    assert requirement_names(iter(_samples())) == ("kit-x", "other", "kit-x", "kit-x")


def test_step29_names_unique():
    from packaging.requirements import requirement_names
    assert requirement_names(iter(_samples()), unique=True) == ("kit-x", "other")


def test_step30_names_extras():
    from packaging.requirements import requirement_names
    assert requirement_names(iter(_samples()), unique=True, include_extras=True) == (
        "kit-x[pdf]", "other", "kit-x[img]")


def test_step31_components():
    assert _samples()[0].name_components() == ("kit", "x")


def test_step32_wheel():
    import pytest
    from packaging.utils import InvalidWheelFilename, parse_wheel_filename
    with pytest.raises(InvalidWheelFilename):
        parse_wheel_filename("test-1-١-py3-none-any.whl")
    assert parse_wheel_filename("test-1-12rc-py3-none-any.whl")[2] == (12, "rc")


def test_step33_strict():
    import pytest
    from packaging.utils import InvalidName
    with pytest.raises(InvalidName):
        _samples()[1].matches_name("!BAD", prefix=True, validate=True)
    assert not _samples()[1].matches_name("!BAD")


def test_step34_filter():
    from packaging.requirements import filter_requirements
    a, b, c, d = items = _samples()
    result = filter_requirements(iter(items), "KIT", prefix=True)
    assert result == (a, c, d) and result[0] is a and result[-1] is d
    assert filter_requirements(items, "kit") == ()


def test_step35_filter_unique():
    from packaging.requirements import filter_requirements
    items = _samples()
    selected = filter_requirements(iter(items), "kit_x", unique=True)
    assert selected == (items[0],) and selected[0] is items[0]


def test_step36_filter_limit():
    import pytest
    from packaging.requirements import filter_requirements
    items = _samples()
    assert filter_requirements(items, "kIt", prefix=True, limit=0) == ()
    assert filter_requirements(items, "kit", prefix=True, limit=2) == (items[0], items[2])
    assert filter_requirements(items, "kit", prefix=True, limit=2, unique=True) == (items[0],)
    for bad, exc in [(-1, ValueError), (False, TypeError), (1.1, TypeError)]:
        with pytest.raises(exc):
            filter_requirements([], "kit", limit=bad)
