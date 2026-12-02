# =============================================================================
# ARMOR-UPDATER - tests/test_registry_tool_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The registry tool when what it leans on fails: ssh-keygen that cannot read or sign, a signature that does not verify, a manifest or a registry that cannot be read, and the
command line without a key. A stand-in for ssh-keygen is used, so no key is made and these tests need no ssh-keygen on the machine."""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
from pathlib import Path

import pytest

from armor_updater import registry_tool as tool, release_registry as rr

BLOB = base64.b64encode(b"k" * 32).decode("ascii")


def _signers(folder: Path, blob: str = BLOB) -> Path:
    path = folder / "allowed_signers"
    path.write_text(f'{rr.IDENTITY} namespaces="git" ssh-ed25519 {blob}\n', encoding="utf-8")
    return path


def _registry(folder: Path) -> Path:
    path = folder / "releases.json"
    path.write_text(rr.render_registry([rr.Release("ARMOR-SERVER", "0.8.1.7", commit="d" * 40)]), encoding="utf-8")
    return path


class FakeKeygen:
    """Plays ssh-keygen: what it answers to `-y` (the public half), to `-Y sign` and to `-Y verify` is set by each test."""

    def __init__(self, public: str = f"ssh-ed25519 {BLOB}\n", public_code: int = 0, sign_code: int = 0, writes_signature: bool = True, verify_code: int = 0) -> None:
        self.public, self.public_code, self.sign_code, self.writes_signature, self.verify_code = public, public_code, sign_code, writes_signature, verify_code
        self.commands: list[list[str]] = []

    def __call__(self, command, **kwargs):
        self.commands.append(list(command))
        if "-y" in command:
            return subprocess.CompletedProcess(command, self.public_code, stdout=self.public, stderr="")
        if "sign" in command:
            if self.writes_signature and self.sign_code == 0:
                Path(command[-1] + ".sig").write_text("signature", encoding="utf-8")
            return subprocess.CompletedProcess(command, self.sign_code, stdout="", stderr="")
        return subprocess.CompletedProcess(command, self.verify_code, stdout="", stderr="")


def test_a_manifest_that_cannot_be_read_leaves_the_project_out_with_a_note(tmp_path: Path):
    (tmp_path / "ARMOR-A").mkdir()
    (tmp_path / "ARMOR-A" / "armor.project.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "ARMOR-B").mkdir()
    (tmp_path / "ARMOR-B" / "armor.project.json").write_text(json.dumps({"name": "no version"}), encoding="utf-8")
    (tmp_path / "ARMOR-C").mkdir()
    (tmp_path / "ARMOR-C" / "armor.project.json").write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
    (tmp_path / "ARMOR-D").mkdir()   # no manifest at all: it is not a project and says nothing
    (tmp_path / "other").mkdir()
    releases, notes = tool.build(tmp_path, runner=FakeKeygen())
    assert releases == []
    assert notes == ["ARMOR-A: the manifest cannot be read", "ARMOR-B: the manifest cannot be read", "ARMOR-C: the manifest cannot be read"]


def test_a_tag_that_git_does_not_find_or_answers_empty_leaves_the_project_out(tmp_path: Path):
    (tmp_path / "ARMOR-A").mkdir()
    (tmp_path / "ARMOR-A" / "armor.project.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")
    for code, out in ((1, "abc\n"), (0, "\n")):
        releases, notes = tool.build(tmp_path, runner=lambda command, code=code, out=out, **kw: subprocess.CompletedProcess(command, code, stdout=out, stderr=""))
        assert releases == [] and notes == ["ARMOR-A: no tag v1.0.0 (left out)"]


@pytest.mark.parametrize("public, code", [("", 0), ("ssh-ed25519\n", 0), ("ssh-ed25519 AAAA\n", 1)])
def test_a_key_that_ssh_keygen_cannot_give_the_public_half_of_is_refused(tmp_path: Path, public: str, code: int):
    with pytest.raises(tool.RegistryToolError, match="cannot read that key"):
        tool.public_half(tmp_path / "key", runner=FakeKeygen(public=public, public_code=code))


def test_a_signing_that_fails_leaves_no_old_signature_behind_and_says_why(tmp_path: Path):
    registry, signers = _registry(tmp_path), _signers(tmp_path)
    old = registry.with_name(registry.name + ".sig")
    old.write_text("an old signature that must not stay", encoding="utf-8")
    with pytest.raises(tool.RegistryToolError, match="could not sign"):
        tool.sign(registry, tmp_path / "key", signers, runner=FakeKeygen(sign_code=1))
    assert not old.exists()


def test_a_signing_that_writes_no_signature_file_is_a_failure(tmp_path: Path):
    registry, signers = _registry(tmp_path), _signers(tmp_path)
    with pytest.raises(tool.RegistryToolError, match="could not sign"):
        tool.sign(registry, tmp_path / "key", signers, runner=FakeKeygen(writes_signature=False))
    assert not registry.with_name(registry.name + ".sig").exists()


def test_a_signature_that_does_not_verify_is_removed_and_the_registry_stays_unsigned(tmp_path: Path):
    registry, signers = _registry(tmp_path), _signers(tmp_path)
    with pytest.raises(tool.RegistryToolError, match="does not verify"):
        tool.sign(registry, tmp_path / "key", signers, runner=FakeKeygen(verify_code=1))
    assert not registry.with_name(registry.name + ".sig").exists()


def test_a_signing_that_works_signs_the_registry_with_the_namespace_of_registries(tmp_path: Path):
    registry, signers, fake = _registry(tmp_path), _signers(tmp_path), FakeKeygen()
    signature = tool.sign(registry, tmp_path / "key", signers, runner=fake)
    assert signature.is_file()
    assert any(command[:3] == ["ssh-keygen", "-Y", "sign"] and rr.NAMESPACE in command for command in fake.commands)


def test_a_registry_that_passes_the_signature_but_cannot_be_read_is_an_error_not_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    registry = tmp_path / "releases.json"
    registry.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(rr, "signature_problem", lambda *a, **k: None)
    with pytest.raises(tool.RegistryToolError, match="cannot be read"):
        tool.verify(registry, tmp_path / "allowed_signers")
    registry.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(tool.RegistryToolError, match="cannot be read"):
        tool.verify(registry, tmp_path / "allowed_signers")


def test_the_signers_are_the_given_file_or_the_pinned_one_and_a_problem_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assert tool._signers(argparse.Namespace(signers=str(tmp_path / "mine"))) == tmp_path / "mine"
    monkeypatch.setattr(tool, "signers_file_for_tags", lambda policy: (None, "the file of signers is damaged"))
    with pytest.raises(tool.RegistryToolError, match="damaged"):
        tool._signers(argparse.Namespace(signers=None))
    monkeypatch.setattr(tool, "signers_file_for_tags", lambda policy: (None, None))
    with pytest.raises(tool.RegistryToolError, match="--signers"):
        tool._signers(argparse.Namespace(signers=None))
    monkeypatch.setattr(tool, "signers_file_for_tags", lambda policy: (str(tmp_path / "shipped"), None))
    assert tool._signers(argparse.Namespace(signers=None)) == tmp_path / "shipped"


def test_the_command_line_says_when_there_is_no_key_and_when_the_registry_is_not_signed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.delenv(tool.KEY_VARIABLE, raising=False)
    registry, signers = _registry(tmp_path), _signers(tmp_path)
    assert tool.main(["sign", str(registry), "--signers", str(signers)]) == 1
    assert "REGISTRY=FAIL no key" in capsys.readouterr().err
    assert tool.main(["verify", str(registry), "--signers", str(signers)]) == 1
    assert "no signature" in capsys.readouterr().err


def test_the_command_line_lists_the_pinned_keys_and_notes_what_the_build_left_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert tool.main(["keys"]) == 0
    assert capsys.readouterr().out.split() == sorted(tool.PINNED_SIGNER_FINGERPRINTS)
    (tmp_path / "ARMOR-A").mkdir()
    (tmp_path / "ARMOR-A" / "armor.project.json").write_text("{", encoding="utf-8")
    out = tmp_path / "releases.json"
    assert tool.main(["build", "--root", str(tmp_path), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "note: ARMOR-A: the manifest cannot be read" in printed
    assert "REGISTRY=WRITTEN releases=0 left_out=1" in printed
    assert rr.parse_registry(out.read_text(encoding="utf-8")) == []
