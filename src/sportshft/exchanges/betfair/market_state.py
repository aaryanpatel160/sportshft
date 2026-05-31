from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sportshft.core.models import MarketSnapshot, PriceLevel, RunnerBook


BETFAIR_EXCHANGE = "betfair"


@dataclass(slots=True)
class BetfairRunnerBook:
    selection_id: int
    name: str | None = None
    status: str | None = None
    last_traded_price: float | None = None
    total_matched: float | None = None
    best_available_to_back: list[PriceLevel] = field(default_factory=list)
    best_available_to_lay: list[PriceLevel] = field(default_factory=list)


@dataclass(slots=True)
class BetfairMarketBookState:
    market_id: str
    market_name: str | None = None
    event_name: str | None = None
    market_time: str | None = None
    status: str | None = None
    in_play: bool | None = None
    publish_time_ms: int | None = None
    runners: dict[int, BetfairRunnerBook] = field(default_factory=dict)

    def apply_market_change(self, message: dict[str, Any]) -> None:
        publish_time = message.get("pt")
        if isinstance(publish_time, int):
            self.publish_time_ms = publish_time

        for market_change in message.get("mc", []):
            if not isinstance(market_change, dict):
                continue
            market_definition = market_change.get("marketDefinition")
            if isinstance(market_definition, dict):
                self._apply_market_definition(market_definition)

            for runner_change in market_change.get("rc", []):
                if isinstance(runner_change, dict):
                    self._apply_runner_change(runner_change)

    def seed_from_catalogue(self, catalogue: dict[str, Any]) -> None:
        self.market_name = _str_or_none(catalogue.get("marketName")) or self.market_name
        self.market_time = _str_or_none(catalogue.get("marketStartTime")) or self.market_time
        event = catalogue.get("event")
        if isinstance(event, dict):
            self.event_name = _str_or_none(event.get("name")) or self.event_name

        for runner in catalogue.get("runners", []):
            if not isinstance(runner, dict):
                continue
            selection_id = runner.get("selectionId")
            if isinstance(selection_id, int):
                self.runners.setdefault(selection_id, BetfairRunnerBook(selection_id))
                self.runners[selection_id].name = _str_or_none(runner.get("runnerName"))

    def to_snapshot(self, received_time_ns: int | None = None) -> MarketSnapshot:
        return MarketSnapshot(
            exchange=BETFAIR_EXCHANGE,
            exchange_market_id=self.market_id,
            market_name=self.market_name,
            event_name=self.event_name,
            start_time=self.market_time,
            status=self.status,
            in_play=self.in_play,
            publish_time_ms=self.publish_time_ms,
            received_time_ns=received_time_ns or time.perf_counter_ns(),
            runners=tuple(
                RunnerBook(
                    exchange_runner_id=str(runner.selection_id),
                    name=runner.name,
                    status=runner.status,
                    best_back=_first_level(runner.best_available_to_back),
                    best_lay=_first_level(runner.best_available_to_lay),
                    last_traded_price=runner.last_traded_price,
                    total_matched=runner.total_matched,
                )
                for runner in sorted(
                    self.runners.values(), key=lambda item: item.selection_id
                )
            ),
        )

    def snapshot_lines(self, limit: int = 6) -> list[str]:
        lines: list[str] = []
        for runner in self.to_snapshot().runners[:limit]:
            back = _format_level(runner.best_back)
            lay = _format_level(runner.best_lay)
            lines.append(
                f"{runner.exchange_runner_id} {runner.name or ''} "
                f"back={back} lay={lay} ltp={runner.last_traded_price}"
            )
        return lines

    def _apply_market_definition(self, market_definition: dict[str, Any]) -> None:
        self.status = _str_or_none(market_definition.get("status")) or self.status
        self.in_play = _bool_or_none(market_definition.get("inPlay"))
        self.market_time = _str_or_none(market_definition.get("marketTime")) or self.market_time

        for runner in market_definition.get("runners", []):
            if not isinstance(runner, dict):
                continue
            selection_id = runner.get("id")
            if not isinstance(selection_id, int):
                continue
            book = self.runners.setdefault(selection_id, BetfairRunnerBook(selection_id))
            book.name = _str_or_none(runner.get("name")) or book.name
            book.status = _str_or_none(runner.get("status")) or book.status

    def _apply_runner_change(self, runner_change: dict[str, Any]) -> None:
        selection_id = runner_change.get("id")
        if not isinstance(selection_id, int):
            return
        book = self.runners.setdefault(selection_id, BetfairRunnerBook(selection_id))

        if "ltp" in runner_change:
            book.last_traded_price = _float_or_none(runner_change.get("ltp"))
        if "tv" in runner_change:
            book.total_matched = _float_or_none(runner_change.get("tv"))
        if "batb" in runner_change:
            book.best_available_to_back = _normalise_ladder(runner_change.get("batb"))
        if "batl" in runner_change:
            book.best_available_to_lay = _normalise_ladder(runner_change.get("batl"))


def _normalise_ladder(value: Any) -> list[PriceLevel]:
    if not isinstance(value, list):
        return []
    levels: list[PriceLevel] = []
    for level in value:
        if (
            isinstance(level, list)
            and len(level) >= 3
            and isinstance(level[1], int | float)
            and isinstance(level[2], int | float)
        ):
            levels.append(PriceLevel(price=float(level[1]), size=float(level[2])))
    return levels


def _first_level(levels: list[PriceLevel]) -> PriceLevel | None:
    return levels[0] if levels else None


def _format_level(level: PriceLevel | None) -> str:
    if level is None:
        return "-"
    return f"{level.price:g}@{level.size:g}"


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _float_or_none(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None
