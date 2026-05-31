from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sportshft.core.models import MarketSnapshot, PriceLevel
from sportshft.exchanges.betfair.client import load_env_file
from sportshft.exchanges.matchbook.client import MatchbookClient, MatchbookConfig
from sportshft.exchanges.matchbook.market_state import MatchbookMarketBookState


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll one Matchbook market.")
    parser.add_argument("--event-id", default=None, help="Matchbook event id")
    parser.add_argument("--market-id", default=None, help="Matchbook market id")
    parser.add_argument("--seconds", type=float, default=20.0, help="How long to poll for")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between polls")
    parser.add_argument("--snapshot-every", type=int, default=1, help="Print every N polls")
    parser.add_argument("--sport-ids", default=None, help="Optional Matchbook sport id filter")
    args = parser.parse_args()

    load_env_file(ROOT / ".env")
    config = MatchbookConfig.from_env(ROOT)
    client = MatchbookClient(config)
    session = client.login()

    event_id = args.event_id or os.environ.get("MATCHBOOK_EVENT_ID", "").strip()
    market_id = args.market_id or os.environ.get("MATCHBOOK_MARKET_ID", "").strip()

    if event_id and market_id:
        event = client.get_event(event_id, session.token, include_prices=False)
        market = client.get_market(event_id, market_id, session.token, include_prices=True)
        print(f"Using Matchbook event_id={event_id} market_id={market_id}")
    else:
        event, market = client.find_first_open_market(
            session.token,
            sport_ids=args.sport_ids or os.environ.get("MATCHBOOK_SPORT_IDS", "").strip() or None,
        )
        event_id = str(event["id"])
        market_id = str(market["id"])
        print(f"Discovered Matchbook market: event_id={event_id} market_id={market_id}")

    state = MatchbookMarketBookState.from_event_market(event, market)
    print_market_header(state.to_snapshot())

    deadline = datetime.now(UTC).timestamp() + args.seconds
    polls = 0
    while datetime.now(UTC).timestamp() < deadline:
        started_ns = time.perf_counter_ns()
        market = client.get_market(event_id, market_id, session.token, include_prices=True)
        received_ns = time.perf_counter_ns()
        state.apply_event_market(event, market)
        polls += 1

        if polls == 1 or polls % args.snapshot_every == 0:
            print_snapshot(state.to_snapshot(received_ns), polls, received_ns - started_ns)

        sleep_for = args.interval - ((time.perf_counter_ns() - started_ns) / 1_000_000_000)
        if sleep_for > 0:
            time.sleep(sleep_for)

    print(f"Finished Matchbook ingest: polls={polls} event_id={event_id} market_id={market_id}")
    print_usage(client)
    return 0


def print_market_header(snapshot: MarketSnapshot) -> None:
    label = " / ".join(
        part
        for part in (snapshot.event_name, snapshot.market_name, snapshot.start_time)
        if part
    )
    print(
        f"Market: {snapshot.exchange}:{snapshot.exchange_market_id}"
        + (f" ({label})" if label else "")
    )


def print_snapshot(snapshot: MarketSnapshot, polls: int, latency_ns: int) -> None:
    print(
        f"Poll {polls}: exchange={snapshot.exchange} "
        f"status={snapshot.status} inPlay={snapshot.in_play} "
        f"latencyMs={latency_ns / 1_000_000:.2f}"
    )
    for runner in snapshot.runners[:6]:
        print(
            f"  {runner.exchange_runner_id} {runner.name or ''} "
            f"back={format_level(runner.best_back)} "
            f"lay={format_level(runner.best_lay)} "
            f"volume={runner.total_matched}"
        )


def format_level(level: PriceLevel | None) -> str:
    if level is None:
        return "-"
    return f"{level.price:g}@{level.size:g}"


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
    except (OSError, socket.timeout, ValueError, KeyError) as exc:
        print(f"Matchbook one-market ingest failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
