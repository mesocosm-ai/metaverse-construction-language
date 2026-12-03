"""Run the standalone MCL Space reference host.

    python -m mcl_sdk.server --spaces-root ./spaces --port 8765

The host binds loopback by default, serves `/api/space/*` for the host sidebar,
and serves `/api/internal/mcl/*` for the MCL agent tools.
"""

from __future__ import annotations

import argparse

from .http import serve


def main() -> int:
    parser = argparse.ArgumentParser(description="MCL Space reference host")
    parser.add_argument("--spaces-root", required=True, help="directory whose child directories are Spaces")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="", help="optional x-mcl-host-token value")
    args = parser.parse_args()
    serve(args.spaces_root, host=args.host, port=args.port, token=args.token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
