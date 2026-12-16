"""`mcl-file-icons` command line: install, inspect, or print the icon artwork."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from .catalog import FILE_KINDS, PNG_SIZES, SVG_VARIANTS, icon_path, svg_path
from .installer import install, status, uninstall


def _print_result(result) -> None:
    verb = result.action.capitalize()
    if result.dry_run:
        verb += " (dry run)"
    print(f"{verb} on {result.platform}")
    if result.changed:
        for path in result.changed:
            print(f"  {'would update' if result.dry_run else 'updated'}: {path}")
    elif not result.dry_run:
        print("  nothing to change: the file icons are already installed")
    for command in result.commands:
        print(f"  ran: {' '.join(command)}")
    for note in result.notes:
        print(f"  note: {note}")


def _emit(value, as_json: bool) -> None:
    if as_json:
        print(json.dumps(value, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mcl-file-icons",
        description="Install the .mcl / .mcs file icons in the operating system's file manager.",
    )
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("install", "register the icons (idempotent)"),
        ("uninstall", "remove every registration this SDK made"),
        ("status", "report whether the icons are installed"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--json", action="store_true", help="print machine-readable JSON")
        if name == "install":
            sub.add_argument("--dry-run", action="store_true", help="report what would change without writing")

    assets = subparsers.add_parser("assets", help="print icon artwork paths")
    assets.add_argument("--json", action="store_true", help="print machine-readable JSON")
    assets.add_argument("--kind", choices=[kind.kind for kind in FILE_KINDS], help="limit to one source language")
    assets.add_argument("--format", choices=("svg", "png", "icns", "ico"), default="png")
    assets.add_argument("--variant", choices=SVG_VARIANTS, default="color", help="SVG variant (with --format svg)")
    assets.add_argument("--size", type=int, choices=PNG_SIZES, help="PNG size (with --format png)")

    args = parser.parse_args(argv)
    as_json = getattr(args, "json", False)
    kinds = [kind.kind for kind in FILE_KINDS if not args.kind or kind.kind == args.kind] if args.command == "assets" else []

    try:
        if args.command == "install":
            result = install(dry_run=args.dry_run)
            _emit(result.__dict__, as_json)
            if not as_json:
                _print_result(result)
            return 0
        if args.command == "uninstall":
            result = uninstall()
            _emit(result.__dict__, as_json)
            if not as_json:
                _print_result(result)
            return 0
        if args.command == "status":
            report = status()
            _emit(report, as_json)
            if not as_json:
                state = "installed" if report["installed"] else "not installed"
                print(f"{report['platform']}: {state} ({report['location']})")
                print(f"  file types: {', '.join(report['registered_types'])}")
            return 0

        entries = []
        for kind in kinds:
            if args.format == "svg":
                entries.append({"kind": kind, "format": "svg", "variant": args.variant, "path": str(svg_path(kind, args.variant))})
            elif args.format == "png":
                sizes = [args.size] if args.size else list(PNG_SIZES)
                entries += [
                    {"kind": kind, "format": "png", "size": size, "path": str(icon_path(kind, "png", size))}
                    for size in sizes
                ]
            else:
                entries.append({"kind": kind, "format": args.format, "path": str(icon_path(kind, args.format))})
        _emit(entries, as_json)
        if not as_json:
            for entry in entries:
                print(entry["path"])
        return 0
    except NotImplementedError as error:
        if as_json:
            _emit({"error": str(error)}, True)
        else:
            print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
