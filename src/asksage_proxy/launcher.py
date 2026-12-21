"""The ``asksage-proxy`` → ``llm-rosetta`` migration signpost.

Since 1.0 this distribution carries no server: the proxy is
``llm-rosetta-gateway`` and the AskSage shims live in the ``asksage``
extension.  This module owns only what the old command still needs to say:
where the legacy file is, which ``llm-rosetta`` commands migrate and start the
gateway, and how to run them for ``--run``.

``llm-rosetta asksage migrate`` owns the translation; the helper decides
whether to reuse, merge or replace the gateway config.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

#: The extension that ships the AskSage shims.
EXT_ID = "asksage"
#: The official extension index.  Core's default points at ``ext-contrib``,
#: which does not carry this vendor, so the signpost always names this one.
EXT_INDEX_URL = (
    "https://github.com/Oaklight/llm-rosetta-ext-argonne/"
    "releases/latest/download/index.json"
)
#: File names the old server read, in its documented search order.
LEGACY_NAMES = ("config.yaml", "asksage_proxy_config.yaml")
#: What the migration writes when no ``--output`` is given.
GATEWAY_CONFIG_NAME = "config.jsonc"


def default_gateway_config() -> Path:
    """Return the path ``llm-rosetta asksage migrate`` writes by default.

    The gateway keeps one per-user ROOT; ``LLM_ROSETTA_HOME`` moves it and the
    command's own default follows the same resolver.  The file sits beside the
    gateway's ``config.jsonc`` and its ``extensions/``, ``data/`` and
    ``state/`` directories.
    """
    from llm_rosetta.api import paths

    return paths.root() / GATEWAY_CONFIG_NAME


def find_legacy_config(explicit: str | os.PathLike[str] | None = None) -> Path | None:
    """Return the legacy YAML file to migrate, or ``None``.

    An explicit path is returned even when it is missing: a caller that turns
    that into an error reports the typo instead of silently searching
    elsewhere.  Otherwise the search follows the old server's documentation.
    """
    if explicit:
        return Path(explicit).expanduser()
    candidates = [
        Path.cwd() / LEGACY_NAMES[0],
        Path.cwd() / LEGACY_NAMES[1],
        Path.home() / ".config" / "asksage_proxy" / LEGACY_NAMES[0],
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def llm_rosetta_command() -> list[str]:
    """Return the argv prefix that runs core, preferring the console script."""
    found = shutil.which("llm-rosetta")
    if found:
        return [found]
    return [sys.executable, "-m", "llm_rosetta"]


def have_llm_rosetta() -> bool:
    """Whether ``llm_rosetta`` is importable in this interpreter."""
    try:
        return importlib.util.find_spec("llm_rosetta") is not None
    except (ImportError, ValueError, AttributeError):  # pragma: no cover - exotic
        return False


def extension_installed(run: Callable[..., Any] = subprocess.run) -> bool:
    """Whether the ``asksage`` extension appears in ``ext list --json``."""
    argv = [*llm_rosetta_command(), "ext", "list", "--json"]
    try:
        proc = run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    if getattr(proc, "returncode", 1) != 0:
        return False
    try:
        document = json.loads(proc.stdout)
    except (TypeError, ValueError):
        return False
    rows = document.get("extensions") if isinstance(document, Mapping) else None
    return any(
        isinstance(row, Mapping) and row.get("id") == EXT_ID for row in rows or ()
    )


def install_argv(index: str | None = None) -> list[str]:
    """Return the argv that installs the extension."""
    argv = [*llm_rosetta_command(), "ext", "install", EXT_ID]
    if index:
        argv += ["--index", index]
    return argv


def migrate_argv(legacy: Path, config: Path, *, force: bool = False) -> list[str]:
    """Return the argv that migrates *legacy* into *config*."""
    argv = [
        *llm_rosetta_command(),
        EXT_ID,
        "migrate",
        str(legacy),
        "--output",
        str(config),
    ]
    if force:
        argv.append("--force")
    return argv


def config_argv(config: Path, *, show: bool = False, edit: bool = False) -> list[str]:
    """Return the argv that reads the migrated document."""
    argv = [*llm_rosetta_command(), EXT_ID, "config", str(config)]
    if edit:
        argv.append("--edit")
    elif show:
        argv.append("--show")
    return argv


def serve_argv(
    config: Path,
    *,
    host: str | None = None,
    port: int | None = None,
    log_level: str | None = None,
) -> list[str]:
    """Return the argv that serves *config*."""
    argv = [
        *llm_rosetta_command(),
        "gateway",
        "serve",
        "--config",
        str(config),
        "--no-banner",
    ]
    if host:
        argv += ["--host", str(host)]
    if port:
        argv += ["--port", str(port)]
    if log_level:
        argv += ["--log-level", log_level]
    return argv


def cert_path(legacy: Path | None) -> str | None:
    """Return the legacy ``cert_path``, if the file declares one.

    The gateway's HTTP client builds its trust store with
    ``ssl.create_default_context()``, which reads ``SSL_CERT_FILE``.  Reading
    the one key is not a migration: a missing file, an unreadable file or a
    core without the YAML contract all mean "nothing to add".
    """
    if legacy is None or not legacy.is_file():
        return None
    try:
        from llm_rosetta.contracts.yaml import load as load_yaml

        document = load_yaml(legacy.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a bad file is reported by migrate itself
        return None
    value = document.get("cert_path") if isinstance(document, Mapping) else None
    return str(value) if isinstance(value, str) and value.strip() else None


def child_env(
    cert: str | None, environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Return the environment for the gateway process."""
    env = dict(environ if environ is not None else os.environ)
    if cert:
        env["SSL_CERT_FILE"] = str(Path(cert).expanduser())
    return env


def stop_service_notice(port: int | None = None) -> str:
    """Return the instruction for retiring the old server."""
    where = f" on port {port}" if port else ""
    shown = port or 50733
    return (
        f"The old AskSage proxy is not the gateway; if it still runs{where},\n"
        "stop it first:\n"
        "  systemctl --user stop asksage-proxy    # or: sudo systemctl stop asksage-proxy\n"
        f"  ss -ltnp | grep ':{shown}'             # find a process nobody owns\n"
        "Nothing in this package stops a service for you."
    )


def guide(
    *,
    legacy: Path | None,
    config: Path,
    index: str,
    explicit_legacy: bool = False,
    force: bool = False,
    host: str | None = None,
    port: int | None = None,
) -> str:
    """Return the full migration guide, as text."""
    install = "llm-rosetta ext install asksage --index " + index
    if legacy is not None:
        config_step = "Migrate the legacy config:"
        config_command = f'llm-rosetta asksage migrate "{legacy}" --output "{config}"'
    elif config.is_file():
        config_step = "Use the existing gateway config:"
        config_command = str(config)
    else:
        config_step = "Create the gateway config (interactive):"
        config_command = f"llm-rosetta asksage init --output {shlex.quote(str(config))}"
    serve = f'llm-rosetta gateway serve --config "{config}"'
    if host:
        serve += f" --host {host}"
    if port:
        serve += f" --port {port}"
    if force and legacy is not None:
        config_step = "Replace the entire gateway config with the migration:"
        config_command += " --force"
    elif explicit_legacy and legacy is not None and config.is_file():
        config_step = "Merge the named legacy file at startup (step 4):"
        config_command = "Conflicting provider or model entries will stop the import."
        serve = shlex.join(
            [
                "asksage-proxy",
                str(legacy),
                "--output",
                str(config),
                "--run",
                "--index",
                index,
                *(["--host", host] if host else []),
                *(["--port", str(port)] if port else []),
            ]
        )
    elif legacy is not None and config.is_file():
        config_step = "Reuse the existing gateway config:"
        config_command = str(config)

    lines = [
        "",
        "asksage-proxy is now a migration helper; the proxy is llm-rosetta-gateway.",
        "",
        "1. Install the AskSage extension (once):",
        f"   {install}",
        "",
        "2. " + config_step,
        f"   {config_command}",
        "",
        "3. Stop the old server:",
        "   " + stop_service_notice(port).replace("\n", "\n   "),
        "",
        "4. Start the gateway:",
        f"   {serve}",
        "",
        "`asksage-proxy --run` performs steps 1, 2 and 4 for you.",
        "The admin panel is at http://<host>:<port>/admin.",
    ]
    return "\n".join(lines)


def fail(message: str, code: int = 2) -> int:
    """Write *message* to stderr and return *code*."""
    print(message, file=sys.stderr, flush=True)
    return code


def run_steps(
    *,
    installed: bool,
    legacy: Path | None,
    config: Path,
    index: str,
    force: bool = False,
    explicit_legacy: bool = False,
    host: str | None = None,
    port: int | None = None,
    log_level: str | None = None,
) -> int:
    """Install, configure and exec the gateway; return an exit code on failure.

    The gateway replaces this process so that a stop signal reaches it directly.
    """
    needs_init = legacy is None and not config.is_file()
    if needs_init and not sys.stdin.isatty():
        return fail(
            f"No gateway config at {config} and stdin is not a terminal. "
            "Run again in a terminal for interactive setup, pass a legacy YAML, "
            "or prepare the config with `llm-rosetta asksage init --no-input "
            f'--api-key "$ASKSAGE_API_KEY" --output {shlex.quote(str(config))}` '
            "after installing the extension."
        )
    if not installed:
        code = subprocess.call(install_argv(index))
        if code != 0:
            return code
    if needs_init:
        code = subprocess.call(
            [*llm_rosetta_command(), EXT_ID, "init", "--output", str(config)]
        )
        if code != 0:
            return code
    elif explicit_legacy and legacy is not None and not force:
        from .merge import merge_legacy

        try:
            merge_legacy(
                config, migrate_argv(legacy, config), env=child_env(cert_path(legacy))
            )
        except (OSError, ValueError) as exc:
            return fail(str(exc))
    elif legacy is not None and (force or not config.is_file()):
        code = subprocess.call(migrate_argv(legacy, config, force=force))
        if code != 0:
            return code
    if not config.is_file():
        return fail(
            f"No gateway config at {config} after setup; cannot start the gateway."
        )
    argv = serve_argv(config, host=host, port=port, log_level=log_level)
    os.execvpe(argv[0], argv, child_env(cert_path(legacy)))
    return 0  # pragma: no cover - execvpe never returns


__all__ = [
    "EXT_ID",
    "EXT_INDEX_URL",
    "GATEWAY_CONFIG_NAME",
    "LEGACY_NAMES",
    "cert_path",
    "child_env",
    "config_argv",
    "default_gateway_config",
    "extension_installed",
    "fail",
    "find_legacy_config",
    "guide",
    "have_llm_rosetta",
    "install_argv",
    "llm_rosetta_command",
    "migrate_argv",
    "run_steps",
    "serve_argv",
    "stop_service_notice",
]
