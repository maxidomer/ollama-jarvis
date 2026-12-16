from __future__ import annotations

import sys

from jarvis.config import ensure_workspace, load_config
from jarvis.web_server import run_app


def main():
    config = load_config()
    try:
        ensure_workspace(config)
    except OSError as exc:
        print(f"Не удалось открыть рабочую папку: {exc}", file=sys.stderr)
        return 1
    return run_app(config)


if __name__ == "__main__":
    raise SystemExit(main())
