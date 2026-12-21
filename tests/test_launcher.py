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


def test_guide_reuses_existing_config_without_init(tmp_path: Path) -> None:
    config = tmp_path / "asksage.jsonc"
    config.write_text("{}")
    text = launcher.guide(legacy=None, config=config, index="i")
    assert "Use the existing gateway config:" in text
    assert str(config) in text
    assert "asksage init" not in text


@pytest.mark.parametrize("legacy_ca", [None, "~/legacy-ca.pem"])
def test_run_steps_installs_then_migrates_then_execs(
    legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy_ca: str | None
) -> None:
    config = tmp_path / "asksage.jsonc"
    calls: list[list[str]] = []
    monkeypatch.setenv("HOME", str(tmp_path))
    inherited_ca = str(tmp_path / "inherited.pem")
    monkeypatch.setenv("SSL_CERT_FILE", inherited_ca)
    if legacy_ca:
        with legacy.open("a", encoding="utf-8") as stream:
            stream.write(f"cert_path: {legacy_ca}\n")
    expected_ca = str(tmp_path / "legacy-ca.pem") if legacy_ca else inherited_ca

    def fake_call(argv: list[str], *, env: dict[str, str] | None = None) -> int:
        calls.append(argv)
        if "migrate" in argv:
            assert env is not None and env["SSL_CERT_FILE"] == expected_ca
            config.write_text("{}", encoding="utf-8")
        else:
            assert env is None
        return 0

    def fake_exec(file: str, argv: list[str], env: dict[str, str]) -> None:
        assert env["SSL_CERT_FILE"] == expected_ca
        calls.append(["exec"])

    monkeypatch.setattr(launcher.subprocess, "call", fake_call)
    monkeypatch.setattr(launcher.os, "execvpe", fake_exec)

    code = launcher.run_steps(installed=False, legacy=legacy, config=config, index="i")

    assert code == 0
    assert "install" in calls[0] and "asksage" in calls[0]
    assert "migrate" in calls[1] and "asksage" in calls[1]
    assert calls[-1] == ["exec"]


def test_guide_offers_init_when_there_is_no_legacy_file(tmp_path: Path) -> None:
    text = launcher.guide(legacy=None, config=tmp_path / "asksage.jsonc", index="i")
    assert "llm-rosetta asksage init" in text
    assert "asksage migrate <legacy-config.yaml>" not in text


@pytest.mark.parametrize(
    ("init_status", "writes_config", "expected"),
    [(0, True, 0), (130, False, 130), (0, False, 2)],
)
def test_fresh_run_installs_then_initializes_before_serving(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    init_status: int,
    writes_config: bool,
    expected: int,
) -> None:
    config = tmp_path / "fresh config.jsonc"
    calls: list[list[str]] = []
    init = ["llm-rosetta", "asksage", "init", "--output", str(config)]

    def fake_call(argv: list[str]) -> int:
        calls.append(argv)
        if argv == init:
            if writes_config:
                config.write_text("{}")
            return init_status
        return 0

    monkeypatch.setattr(launcher.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(launcher, "llm_rosetta_command", lambda: ["llm-rosetta"])
    monkeypatch.setattr(launcher.subprocess, "call", fake_call)
    monkeypatch.setattr(
        launcher.os, "execvpe", lambda exe, argv, env: calls.append(argv)
    )

    assert (
        launcher.run_steps(installed=False, legacy=None, config=config, index="i")
        == expected
    )
    assert calls == [launcher.install_argv("i"), init] + (
        [launcher.serve_argv(config)] if expected == 0 else []
    )


def test_fresh_noninteractive_run_fails_before_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "fresh.jsonc"
    monkeypatch.setattr(launcher.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(
        launcher.subprocess, "call", lambda *args: pytest.fail("unexpected setup")
    )
    monkeypatch.setattr(
        launcher.os, "execvpe", lambda *args: pytest.fail("unexpected serve")
    )

    assert (
        launcher.run_steps(installed=False, legacy=None, config=config, index="i") == 2
    )
    error = capsys.readouterr().err
    assert "stdin is not a terminal" in error
    assert "asksage init --no-input" in error
    assert str(config) in error


def test_noninteractive_run_serves_existing_config_without_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "existing.jsonc"
    config.write_text("{}")
    calls: list[list[str]] = []
    monkeypatch.setattr(launcher.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(
        launcher.subprocess, "call", lambda *args: pytest.fail("unexpected setup")
    )
    monkeypatch.setattr(
        launcher.os, "execvpe", lambda exe, argv, env: calls.append(argv)
    )

    assert (
        launcher.run_steps(installed=True, legacy=None, config=config, index="i") == 0
    )
    assert calls == [launcher.serve_argv(config)]
