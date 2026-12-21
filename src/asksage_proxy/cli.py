"""Command line entry point for ``asksage-proxy``.

Since 1.0 the package is a migration helper.  The proxy is
``llm-rosetta-gateway`` and the AskSage shims are the ``asksage`` extension;
this command finds the old ``config.yaml`` and prints what to run: install the
extension, migrate the config, stop the old server, start the gateway.
``--run`` performs those steps instead of printing them.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, launcher

EXIT_CONFIG = 2


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser."""
    parser = argparse.ArgumentParser(
        prog="asksage-proxy",
        description=(
            "Migrate an AskSage proxy deployment to llm-rosetta and print the "
            "gateway start command. The proxy itself is llm-rosetta-gateway."
        ),
        epilog=(
            "Docs: https://github.com/Oaklight/asksage-proxy\n"
            "The gateway's admin panel is at http://<host>:<port>/admin."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "config",
        nargs="?",
        help="Path to the legacy config.yaml (optional; searched if omitted)",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="where the migration writes (default: <gateway ROOT>/config.jsonc; see `llm-rosetta gateway paths`)",
    )
    parser.add_argument(
        "--index",
        help=f"extension index URL (default: {launcher.EXT_INDEX_URL})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace the entire gateway config with the legacy migration (drops unrelated settings)",
    )
    parser.add_argument("--host", "-H", help="Listening host passed to the gateway")
    parser.add_argument(
        "--port", "-p", type=int, help="Listening port passed to the gateway"
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Use debug logging when running"
    )
    parser.add_argument(
        "--path",
        action="store_true",
        help="Print where the migrated gateway config lives and exit",
    )
    parser.add_argument(
        "--show",
        "-s",
        action="store_true",
        help="Print the migrated gateway config and exit",
    )
    parser.add_argument(
        "--edit",
        "-e",
        action="store_true",
        help="Open the migrated gateway config in $EDITOR",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Install the extension, migrate or interactively initialize the config, and start the gateway (default: print only)",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _output_path(args: argparse.Namespace) -> Path:
    """Return the gateway config path the command reads or writes."""
    return (
        Path(args.output).expanduser()
        if args.output
        else launcher.default_gateway_config()
    )


def _print_config_command(flag: str, config: Path) -> int:
    """Print the ``llm-rosetta asksage config`` command instead of running it."""
    print("Run:", flush=True)
    print(f'  llm-rosetta {launcher.EXT_ID} config {flag} "{config}"', flush=True)
    return 0


def _main(argv: Sequence[str] | None = None) -> int:
    """Print the migration guide, or run it with ``--run``."""
    args = build_parser().parse_args(argv)
    config = _output_path(args)
    legacy = launcher.find_legacy_config(args.config)

    if args.path:
        print(config)
        return 0
    if args.show or args.edit:
        return _print_config_command("--show" if args.show else "--edit", config)

    if legacy is not None and not legacy.is_file():
        return launcher.fail(f"Config file not found: {legacy}")

    print(
        launcher.guide(
            legacy=legacy,
            config=config,
            explicit_legacy=args.config is not None,
            force=args.force,
            index=args.index or launcher.EXT_INDEX_URL,
            host=args.host,
            port=args.port,
        ),
        flush=True,
    )
    if not args.run:
        return 0

    if not launcher.have_llm_rosetta():
        return launcher.fail(
            "llm-rosetta is not installed; pip install 'llm-rosetta[gateway]'"
        )

    return launcher.run_steps(
        installed=launcher.extension_installed(),
        legacy=legacy,
        config=config,
        index=args.index or launcher.EXT_INDEX_URL,
        force=args.force,
        explicit_legacy=args.config is not None,
        host=args.host,
        port=args.port,
        log_level="debug" if args.verbose else None,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command, turning a terminal interrupt into a clean exit."""
    try:
        return _main(argv)
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["build_parser", "main"]
