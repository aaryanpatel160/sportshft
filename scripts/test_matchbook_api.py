from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sportshft.exchanges.betfair.client import load_env_file
from sportshft.exchanges.matchbook.client import MatchbookClient, MatchbookConfig


def main() -> int:
    load_env_file(ROOT / ".env")
    config = MatchbookConfig.from_env(ROOT)
    client = MatchbookClient(config)

    session = client.login()
    print("Matchbook login: SUCCESS")
    print(f"user_id={session.user_id}")

    session_info = client.get_session(session.token)
    print("Matchbook session validation: SUCCESS")
    print(json.dumps(_redact_session(session_info), indent=2, sort_keys=True))

    event, market = client.find_first_open_market(session.token)
    print(
        "First open market: "
        f"event_id={event.get('id')} market_id={market.get('id')} "
        f"{event.get('name')} / {market.get('name')}"
    )
    print_usage(client)
    return 0


def _redact_session(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: "***" if key in {"session-token", "email", "phone-number"} else _redact_session(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_session(item) for item in value]
    return value


def print_usage(client: MatchbookClient) -> None:
    usage = client.monthly_get_usage()
    if usage is None:
        print("Matchbook monthly GET usage tracking: disabled")
        return
    print(
        "Matchbook monthly GET usage: "
        f"used={usage.used} remaining={usage.remaining} "
        f"limit={usage.limit} month={usage.month} "
        f"usedPct={usage.used_ratio * 100:.4f}%"
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, socket.timeout, ValueError) as exc:
        print(f"Matchbook connection failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
