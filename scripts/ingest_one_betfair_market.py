from __future__ import annotations

import argparse
import os
import socket
import ssl
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sportshft.core.models import MarketSnapshot, PriceLevel
from sportshft.exchanges.betfair.client import (
    BetfairApiClient,
    BetfairConfig,
    load_env_file,
)
from sportshft.exchanges.betfair.market_state import BetfairMarketBookState
from sportshft.exchanges.betfair.stream import BetfairStreamClient


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest one Betfair Exchange Stream market.")
    parser.add_argument("--market-id", default=None, help="Betfair market id, e.g. 1.234567890")
    parser.add_argument("--seconds", type=float, default=20.0, help="How long to ingest for")
    parser.add_argument("--snapshot-every", type=int, default=5, help="Print every N market updates")
    args = parser.parse_args()

    load_env_file(ROOT / ".env")
    config = BetfairConfig.from_env(ROOT)
    stream_client = BetfairStreamClient(config)
    api_client = BetfairApiClient(config)

    session_token = stream_client.login()

    market_id = args.market_id or os.environ.get("BETFAIR_MARKET_ID", "").strip()
    catalogue = None
    if market_id:
        print(f"Using market id {market_id}")
    else:
        catalogue = api_client.find_next_horse_racing_win_market(session_token)
        market_id = catalogue["marketId"]
        print(f"Discovered next horse racing WIN market: {market_id}")

    state = BetfairMarketBookState(market_id)
    if catalogue:
        state.seed_from_catalogue(catalogue)
        print_market_header(state.to_snapshot())

    deadline = datetime.now(UTC).timestamp() + args.seconds
    market_updates = 0
    raw_messages = 0

    with stream_client.open_stream(session_token) as stream:
        print(f"Stream authenticated: connectionId={stream.connection_id}")
        stream.subscribe_to_market(market_id)
        print("Subscribed to market stream")

        while datetime.now(UTC).timestamp() < deadline:
            message = stream.read_message()
            raw_messages += 1
            op = message.get("op")

            if op == "status":
                if message.get("statusCode") != "SUCCESS":
                    raise ValueError(f"Subscription status not successful: {message}")
                print(f"Subscription status: {message.get('statusCode')}")
                continue

            if op != "mcm":
                print(f"Received non-market message: {message}")
                continue

            state.apply_market_change(message)
            market_updates += 1
            if market_updates == 1:
                print_market_header(state.to_snapshot())
            if market_updates == 1 or market_updates % args.snapshot_every == 0:
                print_snapshot(state.to_snapshot(), market_updates)

    print(
        f"Finished ingest: raw_messages={raw_messages} "
        f"market_updates={market_updates} market_id={market_id}"
    )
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


def print_snapshot(snapshot: MarketSnapshot, market_updates: int) -> None:
    print(
        f"Update {market_updates}: exchange={snapshot.exchange} "
        f"status={snapshot.status} inPlay={snapshot.in_play} "
        f"publishTimeMs={snapshot.publish_time_ms}"
    )
    for runner in snapshot.runners[:6]:
        print(
            f"  {runner.exchange_runner_id} {runner.name or ''} "
            f"back={format_level(runner.best_back)} "
            f"lay={format_level(runner.best_lay)} "
            f"ltp={runner.last_traded_price}"
        )


def format_level(level: PriceLevel | None) -> str:
    if level is None:
        return "-"
    return f"{level.price:g}@{level.size:g}"


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, socket.timeout, ssl.SSLError, ValueError, KeyError) as exc:
        print(f"Betfair one-market ingest failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
