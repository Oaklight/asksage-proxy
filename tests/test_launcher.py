"""The signpost's argv builders, probes and guide."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from asksage_proxy import launcher


@pytest.fixture()
def legacy(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text("port: 50733\napi_key: k-1\n", encoding="utf-8")
    return path


def test_find_legacy_prefers_config_yaml_in_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "asksage_proxy_config.yaml").write_text("api_key: k\n")
    (tmp_path / "config.yaml").write_text("api_key: k\n")
    assert launcher.find_legacy_config() == tmp_path / "config.yaml"


def test_an_explicit_path_is_returned_even_when_missing(tmp_path: Path) -> None:
    missing = tmp_path / "nope.yaml"
    assert launcher.find_legacy_config(missing) == missing


def test_install_argv_names_the_extension_and_index() -> None:
    argv = launcher.install_argv(launcher.EXT_INDEX_URL)
    assert "ext" in argv and "install" in argv and launcher.EXT_ID in argv
    assert launcher.EXT_INDEX_URL in argv


def test_migrate_argv_points_at_the_extension() -> None:
    argv = launcher.migrate_argv(Path("old.yaml"), Path("new.jsonc"), force=True)
    assert "asksage" in argv and "migrate" in argv
    assert argv.index("migrate") == argv.index("asksage") + 1
    assert "old.yaml" in argv and "new.jsonc" in argv and "--force" in argv


def test_serve_argv_carries_host_and_port() -> None:
    argv = launcher.serve_argv(Path("new.jsonc"), host="0.0.0.0", port=50733)
    assert "gateway" in argv and "serve" in argv
    assert argv.index("serve") == argv.index("gateway") + 1
    assert "--host" in argv and "--port" in argv


def test_extension_installed_parses_the_listing() -> None:
    class Proc:
        returncode = 0
        stdout = json.dumps({"extensions": [{"id": "argo"}, {"id": "asksage"}]})

    assert launcher.extension_installed(run=lambda *a, **k: Proc()) is True


def test_extension_installed_is_false_for_other_ids_or_errors() -> None:
    class Proc:
        returncode = 0
        stdout = json.dumps({"extensions": [{"id": "argo"}]})

    assert launcher.extension_installed(run=lambda *a, **k: Proc()) is False

    class Failed:
        returncode = 2
        stdout = ""

    assert launcher.extension_installed(run=lambda *a, **k: Failed()) is False


def test_guide_names_the_legacy_file_and_the_start_command(legacy: Path) -> None:
    config = Path("/tmp/asksage.jsonc")
    text = launcher.guide(
        legacy=legacy, config=config, index=launcher.EXT_INDEX_URL, port=50733
    )
    assert "ext install asksage" in text
    assert str(legacy) in text
    assert "gateway serve" in text
    assert "50733" in text


def test_guide_says_already_migrated_when_the_config_exists(tmp_path: Path) -> None:
    config = tmp_path / "asksage.jsonc"
    config.write_text("{}")
    text = launcher.guide(legacy=None, config=config, index="i")
    assert "already migrated" in text


def test_run_steps_installs_then_migrates_then_execs(
    legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "asksage.jsonc"
    calls: list[list[str]] = []

    def fake_call(argv: list[str]) -> int:
        calls.append(argv)
        if "migrate" in argv:
            config.write_text("{}", encoding="utf-8")
        return 0

    monkeypatch.setattr(launcher.subprocess, "call", fake_call)
    monkeypatch.setattr(launcher.os, "execvpe", lambda *a: calls.append(["exec"]))

    code = launcher.run_steps(installed=False, legacy=legacy, config=config, index="i")

    assert code == 0
    assert "install" in calls[0] and "asksage" in calls[0]
    assert "migrate" in calls[1] and "asksage" in calls[1]
    assert calls[-1] == ["exec"]


def test_guide_offers_init_when_there_is_no_legacy_file(tmp_path: Path) -> None:
    text = launcher.guide(legacy=None, config=tmp_path / "asksage.jsonc", index="i")
    assert "llm-rosetta asksage init" in text
    assert "asksage migrate <legacy-config.yaml>" not in text
