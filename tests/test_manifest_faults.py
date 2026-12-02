# =============================================================================
# ARMOR-UPDATER - tests/test_manifest_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""A manifest comes from a repository somebody else may have broken or changed: every way it can be wrong must be refused with a sentence that names the field, and none of them may
raise anything but ManifestValidationError (the update that reads it turns that into a refusal; any other exception would abort it half way)."""
from __future__ import annotations

import json
from typing import Any

import pytest

from armor_updater.project_manifest import ManifestValidationError, parse_manifest


def valid() -> dict[str, Any]:
    return {
        "schema_version": "1.0", "ecosystem": "A.R.M.O.R.", "name": "ARMOR-EXAMPLE", "version": "1.2.3", "role": "An example", "stack": "python", "technologies": ["Python", "systemd"],
        "deployment_target": "The central server", "maturity": "functional", "family": "Example family", "parent": None, "native_version": "1.2.3", "build": "python -m build", "notes": "A test.",
    }


def refused(changes: dict[str, Any], removed: tuple[str, ...] = ()) -> str:
    document = valid()
    document.update(changes)
    for key in removed:
        document.pop(key)
    with pytest.raises(ManifestValidationError) as caught:
        parse_manifest(json.dumps(document))
    return str(caught.value)


class TestTheDocument:
    @pytest.mark.parametrize("text", ["[]", "3", "null", '"text"', "true"])
    def test_a_document_that_is_not_an_object_is_refused(self, text):
        with pytest.raises(ManifestValidationError, match="root must be an object"):
            parse_manifest(text)

    @pytest.mark.parametrize("text", ["", "{", "{'a': 1}", "not json"])
    def test_a_document_that_is_not_json_is_refused(self, text):
        with pytest.raises(ManifestValidationError, match="invalid JSON"):
            parse_manifest(text)

    def test_a_missing_field_is_named(self):
        assert "missing field(s): build, notes" in refused({}, removed=("notes", "build"))

    def test_an_unknown_field_is_named(self):
        assert "unknown field(s): colour" in refused({"colour": "red"})

    def test_the_name_must_be_the_repository_it_was_read_from(self):
        with pytest.raises(ManifestValidationError, match="does not match expected repository"):
            parse_manifest(json.dumps(valid()), expected_name="ARMOR-OTHER")


class TestTheStrings:
    @pytest.mark.parametrize("field", ["schema_version", "ecosystem", "name", "version", "role", "stack", "deployment_target", "maturity", "family", "native_version", "notes"])
    @pytest.mark.parametrize("value", ["", "   ", 7, None, ["x"]])
    def test_a_required_text_that_is_empty_or_not_text_is_refused(self, field, value):
        assert f"{field} must be a non-empty string" in refused({field: value})

    def test_another_schema_or_ecosystem_is_refused(self):
        assert "schema_version must be '1.0', got '2.0'" in refused({"schema_version": "2.0"})
        assert "ecosystem must be 'A.R.M.O.R.', got 'Other'" in refused({"ecosystem": "Other"})

    @pytest.mark.parametrize("version", ["1.2", "1.2.3.4.5", "v1.2.3", "1.2.x", "1.2.3 ", "01.2.3-beta"])
    def test_a_version_that_is_not_major_minor_patch_is_refused(self, version):
        assert "version must use MAJOR.MINOR.PATCH" in refused({"version": version, "native_version": version})

    def test_a_native_version_that_is_not_a_version_or_differs_from_the_version_is_refused(self):
        assert "native_version must use MAJOR.MINOR.PATCH" in refused({"native_version": "1.2"})
        assert "native_version '1.2.4' differs from version '1.2.3'" in refused({"native_version": "1.2.4"})

    def test_a_maturity_outside_the_four_known_is_refused(self):
        assert "unsupported maturity: 'finished'" in refused({"maturity": "finished"})

    @pytest.mark.parametrize("value", [3, True, ["a"], {"a": 1}])
    def test_a_build_that_is_not_text_is_refused(self, value):
        assert "build must be a string" in refused({"build": value})

    @pytest.mark.parametrize("value", ["", "  ", 3, ["ARMOR-SERVER"]])
    def test_a_parent_that_is_not_a_name_or_null_is_refused(self, value):
        assert "parent must be a non-empty string or null" in refused({"parent": value})


class TestTheTechnologies:
    @pytest.mark.parametrize("value", [[], "Python", None, ["Python", "Python"], ["Python", ""], ["Python", 3], ["  "], {"a": "b"}])
    def test_technologies_must_be_a_non_empty_list_of_unique_texts(self, value):
        assert "technologies must be a non-empty unique string array" in refused({"technologies": value})


class TestTheService:
    def with_service(self, service: Any) -> str:
        return refused({"service": service})

    def test_a_service_that_is_not_an_object_is_refused(self):
        assert "service must be an object" in self.with_service(["port"])
        assert "service must be an object" in self.with_service("armor.service")

    def test_an_unknown_key_of_the_service_is_named(self):
        assert "unknown field(s) in service: host" in self.with_service({"port": 80, "host": "x"})

    @pytest.mark.parametrize("port", [0, 65536, -1, True, "80", 80.0, None])
    def test_a_port_outside_one_to_65535_is_refused(self, port):
        assert "service.port must be an integer between 1 and 65535" in self.with_service({"port": port})

    def test_a_health_path_needs_a_port_and_a_leading_slash(self):
        assert "service.health_path requires service.port" in self.with_service({"health_path": "/health", "systemd_unit": "a.service"})
        assert "must be a string starting with '/'" in self.with_service({"port": 80, "health_path": "health"})
        assert "must be a string starting with '/'" in self.with_service({"port": 80, "health_path": 3})

    @pytest.mark.parametrize("unit", ["armor", "armor.timer", 3, None, ""])
    def test_a_unit_that_is_not_a_service_unit_is_refused(self, unit):
        assert "service.systemd_unit must be a string ending in '.service'" in self.with_service({"systemd_unit": unit})

    def test_a_service_with_neither_port_nor_unit_is_refused(self):
        assert "at least one of port or systemd_unit" in self.with_service({})

    def test_a_service_with_both_is_read(self):
        manifest = parse_manifest(json.dumps({**valid(), "service": {"port": 8080, "health_path": "/healthz", "systemd_unit": "armor-example.service"}}))
        assert (manifest.service_port, manifest.service_health_path, manifest.service_systemd_unit) == (8080, "/healthz", "armor-example.service")


class TestTheOptionalFields:
    @pytest.mark.parametrize("value", ["a", {"a": 1}, 3, [3], ["ok", 3], [""], ["-leading-dash"], ["has space"], ["a/b"]])
    def test_requires_must_be_a_list_of_project_names(self, value):
        assert "requires must be an array of project names" in refused({"requires": value})

    def test_requires_must_not_repeat_a_project_or_name_the_project_itself(self):
        assert "requires must not repeat a project" in refused({"requires": ["ARMOR-COMMON", "ARMOR-COMMON"]})
        assert "requires must not name the project itself" in refused({"requires": ["ARMOR-EXAMPLE"]})

    def test_requires_is_read_in_order(self):
        assert parse_manifest(json.dumps({**valid(), "requires": ["ARMOR-COMMON", "ARMOR-NETWORK"]})).requires == ("ARMOR-COMMON", "ARMOR-NETWORK")

    @pytest.mark.parametrize("value", ["", "  ", 3, None, ["x"]])
    def test_an_evidence_record_that_is_not_a_text_is_refused(self, value):
        assert "evidence_record must be a non-empty string" in refused({"evidence_record": value})

    @pytest.mark.parametrize(("value", "expected"), [("1.4.0", "1.4.0"), ("1.4", None), (3, None), (None, None), ("", None), (["1.4.0"], None)])
    def test_a_minimum_of_the_common_project_that_is_not_a_version_is_ignored_not_refused(self, value, expected):
        assert parse_manifest(json.dumps({**valid(), "min_common": value})).min_common == expected

    def test_a_manifest_without_optional_fields_has_no_service_no_requirements_and_no_minimum(self):
        manifest = parse_manifest(json.dumps(valid()))
        assert (manifest.service_port, manifest.service_health_path, manifest.service_systemd_unit, manifest.requires, manifest.min_common) == (None, None, None, (), None)
