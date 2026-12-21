"""Exercise the --run merge with a real gateway draft and a fake translator."""

import json
import subprocess

import pytest
from llm_rosetta_gateway.config.migrate.migrations import CURRENT_VERSION

from asksage_proxy import cli, launcher


@pytest.fixture
def migration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_ROSETTA_HOME", str(tmp_path / "root"))
    legacy = tmp_path / "config.yaml"
    legacy.write_text("api_key: unused\ncert_path: ~/legacy.pem\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "caller.pem"))
    config = tmp_path / "config.jsonc"
    existing = {
        "config_version": CURRENT_VERSION,
        "providers": {"other": {"enabled": False}},
        "models": {"existing": "other"},
        "extensions": {"sources": ["custom"], "install": ["custom:other"]},
        "server": {"port": 8800},
    }
    config.write_text("// operator config\n" + json.dumps(existing))
    incoming = {
        "config_version": CURRENT_VERSION,
        "providers": {"asksage": {"enabled": False, "api_key": "dummy-value"}},
        "models": {"imported": "asksage"},
        "extensions": {"sources": ["argonne"], "install": ["argonne:asksage"]},
        "server": {"port": 50733},
    }
    calls = []

    def translate(argv, **kwargs):
        assert argv[-1] == "--print" and "--force" not in argv
        assert kwargs["env"]["SSL_CERT_FILE"] == str(tmp_path / "legacy.pem")
        calls.append("translate")
        return subprocess.CompletedProcess(
            argv, 0, "// generated\n" + json.dumps(incoming)
        )

    monkeypatch.setattr(launcher, "extension_installed", lambda: True)
    monkeypatch.setattr(subprocess, "run", translate)

    def serve(file, argv, env):
        assert env["SSL_CERT_FILE"] == str(tmp_path / "legacy.pem")
        calls.append("serve")

    monkeypatch.setattr(launcher.os, "execvpe", serve)
    return legacy, config, existing, incoming, calls


def test_explicit_merge_and_retry(migration):
    legacy, config, existing, incoming, calls = migration
    argv = [str(legacy), "--output", str(config), "--run"]
    assert cli.main(argv) == 0
    merged = json.loads(config.read_text())
    assert merged == {
        **existing,
        "providers": existing["providers"] | incoming["providers"],
        "models": existing["models"] | incoming["models"],
        "extensions": {
            "sources": ["custom", "argonne"],
            "install": ["custom:other", "argonne:asksage"],
        },
    }
    before = config.stat()
    assert cli.main(argv) == 0
    assert config.stat().st_ino == before.st_ino
    assert calls == ["translate", "serve"] * 2


@pytest.mark.parametrize(
    ("section", "key"), [("providers", "other"), ("models", "existing")]
)
def test_collision_aborts_whole_import(migration, section, key, capsys):
    legacy, config, _, incoming, calls = migration
    incoming[section][key] = next(iter(incoming[section].values()))
    original = config.read_bytes()
    assert cli.main([str(legacy), "--output", str(config), "--run"]) == 2
    assert calls == ["translate"]
    assert config.read_bytes() == original
    captured = capsys.readouterr()
    assert f"{section}.{key}" in captured.err
    assert "dummy-value" not in captured.out + captured.err


def test_conflicting_config_created_during_translation_survives(migration, monkeypatch):
    legacy, config, _, incoming, calls = migration
    destination = config.with_name("new.jsonc")
    translate = subprocess.run

    def concurrent_create(*args, **kwargs):
        result = translate(*args, **kwargs)
        destination.write_bytes(config.read_bytes())
        return result

    monkeypatch.setattr(subprocess, "run", concurrent_create)
    incoming["models"]["existing"] = "asksage"
    assert cli.main([str(legacy), "--output", str(destination), "--run"]) == 2
    assert destination.read_bytes() == config.read_bytes()
    assert calls == ["translate"]


def test_automatic_discovery_reuses_existing_config(migration):
    _, config, _, _, calls = migration
    original = config.read_bytes()
    assert cli.main(["--output", str(config), "--run"]) == 0
    assert config.read_bytes() == original
    assert calls == ["serve"]


def test_explicit_import_creates_missing_output(migration):
    legacy, config, _, incoming, calls = migration
    destination = config.parent / "new" / "gateway.jsonc"
    assert cli.main([str(legacy), "--output", str(destination), "--run"]) == 0
    assert json.loads(destination.read_text()) == incoming
    assert calls == ["translate", "serve"]


def test_bad_destination_is_not_replaced(migration):
    legacy, config, _, _, calls = migration
    config.write_text("{ invalid JSONC")
    assert cli.main([str(legacy), "--output", str(config), "--run"]) == 2
    assert config.read_text() == "{ invalid JSONC"
    assert calls == ["translate"]


def test_force_requests_full_replacement(migration, monkeypatch, capsys):
    legacy, config, _, _, calls = migration

    def replace(argv, *, env):
        assert env["SSL_CERT_FILE"] == str(legacy.parent / "legacy.pem")
        calls.append(argv)
        return 1

    monkeypatch.setattr(subprocess, "call", replace)
    assert cli.main([str(legacy), "--output", str(config), "--run", "--force"]) == 1
    assert calls == [launcher.migrate_argv(legacy, config, force=True)]
    assert "Replace the entire gateway config" in capsys.readouterr().out
