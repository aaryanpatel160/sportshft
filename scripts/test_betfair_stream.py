from __future__ import annotations

import json
import socket
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sportshft.exchanges.betfair.client import BetfairConfig, load_env_file
from sportshft.exchanges.betfair.stream import BetfairStreamClient


def main() -> int:
    load_env_file(ROOT / ".env")
    config = BetfairConfig.from_env(ROOT)
    client = BetfairStreamClient(config)

    session_token = client.login()
    print("Betfair certificate login: SUCCESS")

    stream_result = client.authenticate_stream(session_token)
    print("Betfair stream authentication: SUCCESS")
    print(json.dumps(stream_result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, socket.timeout, ssl.SSLError, ValueError) as exc:
        print(f"Betfair connection failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
