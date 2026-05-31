from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PriceLevel:
    price: float
    size: float


@dataclass(frozen=True, slots=True)
class RunnerBook:
    exchange_runner_id: str
    name: str | None
    status: str | None
    best_back: PriceLevel | None
    best_lay: PriceLevel | None
    last_traded_price: float | None
    total_matched: float | None


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    exchange: str
    exchange_market_id: str
    market_name: str | None
    event_name: str | None
    start_time: str | None
    status: str | None
    in_play: bool | None
    publish_time_ms: int | None
    received_time_ns: int
    runners: tuple[RunnerBook, ...]
