"""Copy to tests/test_orch_contract.py in the isolated packaging source tree."""
import pytest
from packaging import utils
from packaging.version import Version


def test_step1_release_segments_only_and_no_mutation():
    raw = "2!01.20.0rc2.post3.dev1+local.7"
    version = Version(raw)
    before = str(version), version.release, hash(version)
    for size, expected in ((0, ()), (2, (1, 20)), (3, (1, 20, 0)), (6, (1, 20, 0))):
        assert version.release_prefix(size) == expected
        assert utils.release_prefix(version, size) == expected
        assert utils.release_prefix(raw, size) == expected
    assert (str(version), version.release, hash(version)) == before


def test_step1_invalid_sizes():
    version = Version("1.2")
    for size, error in ((-1, ValueError), (True, TypeError), (False, TypeError),
                        ("2", TypeError), (1.5, TypeError), (None, TypeError)):
        with pytest.raises(error):
            version.release_prefix(size)
        with pytest.raises(error):
            utils.release_prefix(version, size)
        with pytest.raises(error):
            utils.release_prefix("1.2", size)


def test_step2_validated_names_must_end_at_the_last_character():
    assert utils.canonicalize_name("Foo_Bar", validate=True) == "foo-bar"
    for name in ("a\n", "Foo_Bar\n", "foo\r\n", "foo\nbar"):
        with pytest.raises(utils.InvalidName):
            utils.canonicalize_name(name, validate=True)


def test_step2_normalized_names_must_end_at_the_last_character():
    assert utils.is_normalized_name("foo-bar")
    for name in ("a\n", "foo-bar\n", "foo\r\n", "foo\nbar"):
        assert not utils.is_normalized_name(name)


def test_step2_default_unvalidated_mode_unchanged():
    assert utils.canonicalize_name("Foo__Bar\n") == "foo-bar\n"
    assert utils.canonicalize_name("Foo__Bar\n", validate=False) == "foo-bar\n"


def test_step3_optional_padding_preserves_trimming_and_zero():
    version = Version("1!3.4rc2+local")
    for size, expected in ((0, ()), (1, (3,)), (2, (3, 4)), (5, (3, 4, 0, 0, 0))):
        assert version.release_prefix(size, pad=True) == expected
        assert utils.release_prefix(version, size, pad=True) == expected
        assert utils.release_prefix(str(version), size, pad=True) == expected
    assert version.release_prefix(5) == (3, 4)
    assert utils.release_prefix(version, 5, pad=False) == (3, 4)
    assert version.release == (3, 4)


def test_step3_pad_is_keyword_only():
    version = Version("1.2")
    with pytest.raises(TypeError):
        version.release_prefix(3, True)
    with pytest.raises(TypeError):
        utils.release_prefix(version, 3, True)
