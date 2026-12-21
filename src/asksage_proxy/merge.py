"""Apply an extension-generated AskSage document without replacing gateway entries."""

from __future__ import annotations

import subprocess
from pathlib import Path

from llm_rosetta_gateway._vendor import jsonx
from llm_rosetta_gateway.cli._audit import commit_draft
from llm_rosetta_gateway.config.edit import ConfigDraft, ConfigEditError
from llm_rosetta_gateway.config.io import config_lock


def merge_legacy(config: Path, migrate: list[str], *, env: dict[str, str]) -> None:
    """Translate once and commit only if every existing entry can be kept."""
    # Capture the translation once. Its JSONC contains credentials; never echo it.
    result = subprocess.run(
        [*migrate, "--print"], capture_output=True, text=True, check=False, env=env
    )
    if result.returncode:
        raise ValueError(f"AskSage translation failed (exit {result.returncode})")
    try:
        incoming = jsonx.loads(result.stdout)
    except ValueError:
        raise ValueError("AskSage translation did not return valid JSONC") from None
    if not isinstance(incoming, dict) or not all(
        isinstance(incoming.get(key), dict)
        for key in ("providers", "models", "extensions", "server")
    ):
        raise ValueError("AskSage translation did not return a gateway config")

    # Use the same reentrant lock as gateway config edits for the whole merge.
    path = str(config.absolute())
    with config_lock(path):
        draft = ConfigDraft.load(path, defer_migration_write=True)
        if draft.migration_pending:
            raise ValueError(
                f"Migrate the gateway schema at {config} before importing AskSage"
            )
        if not config.exists():
            draft.data.update(incoming)
        else:
            for section in ("providers", "models"):
                current = draft.data[section]
                for name, value in incoming[section].items():
                    if name in current and current[name] != value:
                        raise ValueError(
                            f"Conflicting {section}.{name} in {config}; "
                            "resolve it or choose another --output"
                        )
                    current[name] = value

            extensions = draft.data.setdefault("extensions", {})
            if not isinstance(extensions, dict):
                raise ValueError("Existing extensions setting must be an object")
            for key, wanted in incoming["extensions"].items():
                current = extensions.setdefault(key, [])
                if not isinstance(current, list) or not isinstance(wanted, list):
                    raise ConfigEditError(f"Cannot merge extensions.{key} as a list")
                current.extend(item for item in wanted if item not in current)

        commit_draft(draft)
