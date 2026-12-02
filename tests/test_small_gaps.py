# =============================================================================
# ARMOR-UPDATER - tests/test_small_gaps.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Small corners that the larger test files do not reach: a file of profiles that is wrong in each of the ways it can be, the version patterns of a manifest that match only
partly, and the sentences about a shared-contracts version that is below what a project asks for or not known at all."""
from __future__ import annotations

import json

import pytest

from armor_updater import common_gate, profiles
from armor_updater.version_parse import Version, parse_version


def document(**changes):
    base = {"schema_version": profiles.SCHEMA_VERSION, "profiles": [{"id": "server", "title": {"en": "Server"}, "description": {"en": "The central server"}, "components": ["ARMOR-SERVER"]}]}
    base.update(changes)
    return json.dumps(base)


class TestTheProfilesFile:
    def test_a_good_file_is_read(self):
        loaded = profiles.parse_profiles(document())
        assert loaded.get("server") is not None and loaded.get("nothing") is None
        assert loaded.get("server").label("de") == "Server", "a language without a text falls back to English"
        assert loaded.get("server").about("fr") == "The central server"

    def test_a_profile_repeating_a_project_lists_it_once_in_order(self):
        item = {"id": "p", "title": {"en": "P"}, "description": {"en": "d"}, "components": [" ARMOR-A ", "ARMOR-B", "ARMOR-A"]}
        assert profiles.parse_profiles(document(profiles=[item])).profiles[0].components == ("ARMOR-A", "ARMOR-B")

    @pytest.mark.parametrize("text", ["", "{", "[]", "null"])
    def test_a_file_that_is_not_an_object_of_json_is_refused(self, text):
        with pytest.raises(profiles.ProfilesError):
            profiles.parse_profiles(text)

    def test_another_schema_or_no_profiles_is_refused(self):
        with pytest.raises(profiles.ProfilesError, match="schema_version"):
            profiles.parse_profiles(document(schema_version="9"))
        for empty in ([], {}, "x", None):
            with pytest.raises(profiles.ProfilesError, match="non-empty list"):
                profiles.parse_profiles(document(profiles=empty))

    @pytest.mark.parametrize("item", ["text", 3, {}, {"id": ""}, {"id": "  "}, {"id": 7}])
    def test_a_profile_without_an_id_is_refused(self, item):
        with pytest.raises(profiles.ProfilesError, match="needs an id"):
            profiles.parse_profiles(document(profiles=[item]))

    @pytest.mark.parametrize("components", ["ARMOR-A", [""], [3], ["ok", None], {"a": 1}])
    def test_components_that_are_not_a_list_of_names_are_refused(self, components):
        item = {"id": "p", "title": {"en": "P"}, "description": {"en": "d"}, "components": components}
        with pytest.raises(profiles.ProfilesError, match="components must be a list"):
            profiles.parse_profiles(document(profiles=[item]))

    @pytest.mark.parametrize("texts", [None, {}, "Server", ["Server"], {"de": "Server"}, {"en": ""}, {"en": 3}])
    def test_a_title_or_a_description_without_an_english_text_is_refused(self, texts):
        item = {"id": "p", "title": texts, "description": {"en": "d"}}
        with pytest.raises(profiles.ProfilesError):
            profiles.parse_profiles(document(profiles=[item]))
        item = {"id": "p", "title": {"en": "P"}, "description": texts}
        with pytest.raises(profiles.ProfilesError):
            profiles.parse_profiles(document(profiles=[item]))

    def test_two_profiles_with_the_same_id_are_refused(self):
        item = {"id": "p", "title": {"en": "P"}, "description": {"en": "d"}}
        with pytest.raises(profiles.ProfilesError, match="duplicate profile id p"):
            profiles.parse_profiles(document(profiles=[item, dict(item)]))

    def test_the_flags_are_true_only_when_they_are_exactly_true(self):
        item = {"id": "p", "title": {"en": "P"}, "description": {"en": "d"}, "all_installable": "yes"}
        loaded = profiles.parse_profiles(document(profiles=[item], proposal=1))
        assert loaded.proposal is False and loaded.profiles[0].all_installable is False


class TestVersionPatterns:
    def test_a_pattern_that_does_not_match_gives_no_version_and_never_raises(self):
        assert parse_version("nothing here", r"version = (\d+)\.(\d+)\.(\d+)") is None
        assert parse_version("version = 1.2", r"version = (\d+)\.(\d+)\.(\d+)") is None

    def test_a_pattern_with_too_few_groups_gives_no_version(self):
        assert parse_version("version = 1.2.3", r"version = (\d+)\.(\d+)") is None

    def test_a_fourth_group_makes_a_build_number_and_an_empty_one_does_not(self):
        pattern = r"version = (\d+)\.(\d+)\.(\d+)(?:\.(\d+))?"
        assert str(parse_version("version = 0.8.0.4", pattern)) == "0.8.0.4"
        assert str(parse_version("version = 0.8.0", pattern)) == "0.8.0"

    def test_separate_patterns_are_read_by_part_and_a_missing_part_gives_no_version(self):
        pattern = {"major": r"MAJOR (\d+)", "minor": r"MINOR (\d+)", "patch": r"PATCH (\d+)"}
        assert parse_version("MAJOR 1\nMINOR 2\nPATCH 3", pattern) == Version(1, 2, 3)
        assert parse_version("MAJOR 1\nPATCH 3", pattern) is None

    def test_the_build_part_counts_only_from_0_8_0_and_only_when_it_is_there(self):
        pattern = {"major": r"MAJOR (\d+)", "minor": r"MINOR (\d+)", "patch": r"PATCH (\d+)", "build": r"BUILD (\d+)"}
        assert str(parse_version("MAJOR 0\nMINOR 8\nPATCH 0\nBUILD 5", pattern)) == "0.8.0.5"
        assert str(parse_version("MAJOR 0\nMINOR 7\nPATCH 9\nBUILD 5", pattern)) == "0.7.9"
        assert str(parse_version("MAJOR 0\nMINOR 8\nPATCH 0", pattern)) == "0.8.0"


class TestTheCommonGate:
    def test_a_notice_for_a_version_that_is_below_says_both_versions(self):
        notices = common_gate.notices_for([("ARMOR-SERVER", "1.4.0")], "1.3.9")
        assert [n.status for n in notices] == ["below"]
        assert notices[0].as_dict() == {"project": "ARMOR-SERVER", "required": "1.4.0", "installed": "1.3.9", "status": "below"}
        sentence = common_gate.describe(notices[0], "ARMOR-COMMON")
        assert "1.4.0" in sentence and "1.3.9 is installed" in sentence

    def test_a_notice_for_a_version_that_is_not_known_says_so(self):
        notices = common_gate.notices_for([("ARMOR-SERVER", "1.4.0")], None)
        assert notices[0].status == "unknown" and notices[0].installed is None
        assert "is not known" in common_gate.describe(notices[0], "ARMOR-COMMON")

    def test_an_installed_version_that_is_not_a_version_counts_as_not_known(self):
        assert common_gate.notices_for([("ARMOR-SERVER", "1.4.0")], "main")[0].status == "unknown"

    def test_a_project_that_asks_for_nothing_or_for_a_text_that_is_not_a_version_is_left_alone(self):
        rows = [("A", None), ("B", ""), ("C", "latest"), ("D", "1.2")]
        assert common_gate.notices_for(rows, "1.0.0") == []

    def test_the_gate_can_be_turned_off_and_an_unknown_mode_is_the_default(self):
        assert common_gate.notices_for([("A", "9.0.0")], "1.0.0", "off") == []
        assert common_gate.parse_mode(" OFF ") == "off"
        assert common_gate.parse_mode(7) == common_gate.DEFAULT_MODE == common_gate.parse_mode("sometimes")

    def test_a_fourth_component_is_compared_and_a_missing_one_is_zero(self):
        assert common_gate.version_key("0.8.0.4") == (0, 8, 0, 4)
        assert common_gate.version_key("0.8.0") == (0, 8, 0, 0)
        assert common_gate.notices_for([("A", "0.8.0.4")], "0.8.0") != []
        assert common_gate.notices_for([("A", "0.8.0")], "0.8.0.4") == []
        assert common_gate.version_key(None) is None and common_gate.version_key("1.2") is None
