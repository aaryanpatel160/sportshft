from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sportshft.core.models import MarketSnapshot, PriceLevel, RunnerBook


MATCHBOOK_EXCHANGE = "matchbook"


@dataclass(slots=True)
class MatchbookRunnerBook:
    runner_id: int
    name: str | None = None
    status: str | None = None
    total_matched: float | None = None
    best_available_to_back: list[PriceLevel] = field(default_factory=list)
    best_available_to_lay: list[PriceLevel] = field(default_factory=list)


@dataclass(slots=True)
class MatchbookMarketBookState:
    event_id: int
    market_id: int
    market_name: str | None = None
    event_name: str | None = None
    market_time: str | None = None
    status: str | None = None
    in_play: bool | None = None
    runners: dict[int, MatchbookRunnerBook] = field(default_factory=dict)

    @classmethod
    def from_event_market(
        cls,
        event: dict[str, Any],
        market: dict[str, Any],
    ) -> "MatchbookMarketBookState":
        event_id = _int_or_none(market.get("event-id")) or _int_or_none(event.get("id"))
        market_id = _int_or_none(market.get("id"))
        if event_id is None:
            raise ValueError(f"Matchbook market has no event id: {market!r}")
        if market_id is None:
            raise ValueError(f"Matchbook market has no market id: {market!r}")

        state = cls(event_id=event_id, market_id=market_id)
        state.apply_event_market(event, market)
        return state

    def apply_event_market(
        self,
        event: dict[str, Any] | None,
        market: dict[str, Any],
    ) -> None:
        if event:
            self.event_name = _str_or_none(event.get("name")) or self.event_name
        self.market_name = _str_or_none(market.get("name")) or self.market_name
        self.market_time = _str_or_none(market.get("start")) or self.market_time
        self.status = _str_or_none(market.get("status")) or self.status
        self.in_play = _bool_or_none(market.get("live"))
        if self.in_play is None:
            self.in_play = _bool_or_none(market.get("in-running-flag"))

        runners = market.get("runners")
        if isinstance(runners, list):
            for runner in runners:
                if isinstance(runner, dict):
                    self._apply_runner(runner)

    def to_snapshot(self, received_time_ns: int | None = None) -> MarketSnapshot:
        return MarketSnapshot(
            exchange=MATCHBOOK_EXCHANGE,
            exchange_market_id=str(self.market_id),
            market_name=self.market_name,
            event_name=self.event_name,
            start_time=self.market_time,
            status=self.status,
            in_play=self.in_play,
            publish_time_ms=None,
            received_time_ns=received_time_ns or time.perf_counter_ns(),
            runners=tuple(
                RunnerBook(
                    exchange_runner_id=str(runner.runner_id),
                    name=runner.name,
                    status=runner.status,
                    best_back=_first_level(runner.best_available_to_back),
                    best_lay=_first_level(runner.best_available_to_lay),
                    last_traded_price=None,
                    total_matched=runner.total_matched,
                )
                for runner in sorted(self.runners.values(), key=lambda item: item.runner_id)
            ),
        )

    def _apply_runner(self, runner: dict[str, Any]) -> None:
        runner_id = _int_or_none(runner.get("id"))
        if runner_id is None:
            return
        book = self.runners.setdefault(runner_id, MatchbookRunnerBook(runner_id))
        book.name = _str_or_none(runner.get("name")) or book.name
        book.status = _str_or_none(runner.get("status")) or book.status
        book.total_matched = _float_or_none(runner.get("volume"))
        back, lay = _normalise_prices(runner.get("prices"))
        book.best_available_to_back = back
        book.best_available_to_lay = lay


def _normalise_prices(value: Any) -> tuple[list[PriceLevel], list[PriceLevel]]:
    if not isinstance(value, list):
        return [], []

    backs: list[PriceLevel] = []
    lays: list[PriceLevel] = []
    for price in value:
        if not isinstance(price, dict):
            continue
        odds = _float_or_none(price.get("decimal-odds"))
        if odds is None:
            odds = _float_or_none(price.get("odds"))
        size = _float_or_none(price.get("available-amount"))
        side = _str_or_none(price.get("side"))
        if odds is None or size is None or side is None:
            continue
        level = PriceLevel(price=odds, size=size)
        if side == "back":
            backs.append(level)
        elif side == "lay":
            lays.append(level)

    backs.sort(key=lambda level: level.price, reverse=True)
    lays.sort(key=lambda level: level.price)
    return backs, lays


def _first_level(levels: list[PriceLevel]) -> PriceLevel | None:
    return levels[0] if levels else None


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _float_or_none(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None
