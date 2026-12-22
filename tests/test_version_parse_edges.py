# =============================================================================
# ARMOR-UPDATER - Edges of the version parsing
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The corners of `version_parse` and of the manifest version pattern: patterns that match only in part, the build field below its threshold, ordering and sorting, and
a pattern given in a shape that is neither a text nor a table of fields."""
from __future__ import annotations

import pytest

from armor_updater.project_manifest import VERSION_RE
from armor_updater.version_parse import Version, parse_version

BS = chr(92)
THREE = BS.join(["^(", "d+)", ".(", "d+)", ".(", "d+)$"])
FOUR = BS.join(["^(", "d+)", ".(", "d+)", ".(", "d+)(?:", ".(", "d+))?$"])
FIELD = BS.join(["(", "d+)"])


def fields(**changes):
    base = {key: "^" + key + "=" + FIELD for key in ("major", "minor", "patch", "build")}
    base.update(changes)
    return base


def test_a_pattern_with_fewer_than_three_groups_finds_nothing():
    assert parse_version("1.2", BS.join(["^(", "d+)", ".(", "d+)$"])) is None


def test_no_match_is_none_and_not_an_error():
    assert parse_version("", THREE) is None
    assert parse_version("version unknown", THREE) is None


def test_an_unused_fourth_group_leaves_a_three_part_version():
    found = parse_version("0.8.0", FOUR)
    assert found == Version(0, 8, 0) and not found.has_build and str(found) == "0.8.0"


def test_a_fourth_group_of_zero_is_printed_as_written():
    found = parse_version("0.8.0.0", FOUR)
    assert found.has_build and str(found) == "0.8.0.0"
    assert found == parse_version("0.8.0", FOUR), "comparison ignores whether the build was written"


def test_the_line_anchors_work_on_every_line_of_the_text():
    text = "name = x\nversion = 1.2.3\nother = 9.9.9\n"
    assert str(parse_version(text, "^version = " + BS.join(["(", "d+)", ".(", "d+)", ".(", "d+)"]))) == "1.2.3"


def test_the_first_match_wins():
    assert str(parse_version("1.2.3 and 4.5.6", BS.join(["(", "d+)", ".(", "d+)", ".(", "d+)"]))) == "1.2.3"


@pytest.mark.parametrize("missing", ["major", "minor", "patch"])
def test_a_field_that_does_not_match_gives_none(missing):
    assert parse_version("major=1\nminor=2\npatch=3\n", fields(**{missing: "^nothing=" + FIELD})) is None


def test_the_build_field_is_ignored_below_0_8_0_even_when_it_matches():
    assert str(parse_version("major=0\nminor=7\npatch=99\nbuild=5\n", fields())) == "0.7.99"


def test_the_build_field_counts_exactly_from_0_8_0():
    assert str(parse_version("major=0\nminor=8\npatch=0\nbuild=0\n", fields())) == "0.8.0.0"
    assert str(parse_version("major=1\nminor=0\npatch=0\nbuild=7\n", fields())) == "1.0.0.7"


def test_a_build_field_that_does_not_match_leaves_three_parts():
    assert str(parse_version("major=0\nminor=8\npatch=0\n", fields())) == "0.8.0"


def test_a_table_without_the_build_key_never_reads_a_build():
    table = fields()
    del table["build"]
    assert str(parse_version("major=0\nminor=8\npatch=0\nbuild=4\n", table)) == "0.8.0"


@pytest.mark.parametrize("pattern", [None, 3, ["x"]])
def test_a_pattern_that_is_not_a_text_or_a_table_is_a_type_error(pattern):
    with pytest.raises(TypeError):
        parse_version("1.2.3", pattern)


def test_comparison_covers_every_operator_and_sorts():
    low, high = Version.from_string("0.9.9"), Version.from_string("0.10.0")
    assert low < high and low <= high and high > low and high >= low and low != high
    shuffled = [Version.from_string(text) for text in ("0.8.1.0", "0.7.9", "0.8.0.9", "0.8.0", "0.10.0")]
    assert [str(item) for item in sorted(shuffled)] == ["0.7.9", "0.8.0", "0.8.0.9", "0.8.1.0", "0.10.0"]


def test_equal_versions_are_not_less_and_hash_alike():
    first, second = Version.from_string("1.2.3"), Version.from_string("1.2.3.0")
    assert not first < second and not second < first and first <= second and second <= first
    assert hash(first) == hash(second)


def test_leading_zeros_are_numbers_not_text():
    assert Version.from_string("0.08.0") == Version.from_string("0.8.0")
    assert Version.from_string("0.10.0") > Version.from_string("0.9.0"), "numeric, not alphabetical"


@pytest.mark.parametrize("text", ["1.2.3.", ".1.2.3", "1..3", "1.2.3.4.", "1.2.x"])
def test_empty_or_non_numeric_parts_are_refused(text):
    with pytest.raises(ValueError):
        Version.from_string(text)


def test_the_error_names_the_text_it_could_not_read():
    with pytest.raises(ValueError, match="1.2"):
        Version.from_string("1.2")


@pytest.mark.parametrize("text", ["1.2.3\n", " 1.2.3", "1.2.3 ", "-1.2.3", "+1.2.3", "1.2.3-rc1", "v1.2.3", "1.2", "", "1.2.3.4.5"])
def test_the_manifest_pattern_refuses_what_is_not_exactly_a_version(text):
    assert not VERSION_RE.fullmatch(text)


@pytest.mark.parametrize("text", ["0.0.0", "10.20.30", "0.8.0.0", "99.99.99.99"])
def test_the_manifest_pattern_accepts_the_two_shapes(text):
    assert VERSION_RE.fullmatch(text)
    assert str(Version.from_string(text)) == text


@pytest.mark.parametrize("text", ["-1.2.3", "+1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "1_0.2.3", "1.2.3.4_5", "\u0661.\u0662.\u0663"])
def test_a_version_is_only_the_digits_0_to_9_and_dots(text):
    with pytest.raises(ValueError):
        Version.from_string(text)
    assert not VERSION_RE.fullmatch(text)
