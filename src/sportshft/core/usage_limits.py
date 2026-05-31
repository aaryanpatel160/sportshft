from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class MonthlyUsageLimitExceeded(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class MonthlyUsageSnapshot:
    scope: str
    month: str
    limit: int
    used: int
    remaining: int
    storage_file: Path

    @property
    def used_ratio(self) -> float:
        if self.limit <= 0:
            return 0.0
        return self.used / self.limit


class MonthlyUsageCounter:
    def __init__(
        self,
        *,
        scope: str,
        limit: int,
        storage_file: Path,
        timezone_name: str = "UTC",
        lock_timeout_s: float = 5.0,
    ) -> None:
        if limit <= 0:
            raise ValueError("Monthly usage limit must be greater than zero")
        self._scope = scope
        self._limit = limit
        self._storage_file = storage_file
        self._timezone_name = timezone_name
        self._lock_timeout_s = lock_timeout_s

    def reserve(self, amount: int = 1) -> MonthlyUsageSnapshot:
        if amount <= 0:
            raise ValueError("Usage reservation amount must be greater than zero")

        month = _month_key(self._timezone_name)
        lock_file = self._storage_file.with_suffix(self._storage_file.suffix + ".lock")
        with _FileLock(lock_file, self._lock_timeout_s):
            data = self._read()
            scopes = data.setdefault("scopes", {})
            if not isinstance(scopes, dict):
                scopes = {}
                data["scopes"] = scopes

            raw_record = scopes.get(self._scope)
            record = raw_record if isinstance(raw_record, dict) else {}
            used = int(record.get("used", 0)) if record.get("month") == month else 0
            if used + amount > self._limit:
                raise MonthlyUsageLimitExceeded(
                    f"{self._scope} monthly GET limit exceeded: "
                    f"used={used} limit={self._limit} month={month}"
                )

            used += amount
            scopes[self._scope] = {
                "month": month,
                "used": used,
                "limit": self._limit,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            self._write(data)
            return self._snapshot(month, used)

    def snapshot(self) -> MonthlyUsageSnapshot:
        month = _month_key(self._timezone_name)
        lock_file = self._storage_file.with_suffix(self._storage_file.suffix + ".lock")
        with _FileLock(lock_file, self._lock_timeout_s):
            data = self._read()
            scopes = data.get("scopes")
            raw_record = scopes.get(self._scope) if isinstance(scopes, dict) else None
            record = raw_record if isinstance(raw_record, dict) else {}
            used = int(record.get("used", 0)) if record.get("month") == month else 0
            return self._snapshot(month, used)

    def _snapshot(self, month: str, used: int) -> MonthlyUsageSnapshot:
        return MonthlyUsageSnapshot(
            scope=self._scope,
            month=month,
            limit=self._limit,
            used=used,
            remaining=max(self._limit - used, 0),
            storage_file=self._storage_file,
        )

    def _read(self) -> dict[str, Any]:
        if not self._storage_file.exists():
            return {"version": 1, "scopes": {}}
        try:
            data = json.loads(self._storage_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Usage file contains invalid JSON: {self._storage_file}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Usage file must contain a JSON object: {self._storage_file}")
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self._storage_file.parent.mkdir(parents=True, exist_ok=True)
        temp_file = self._storage_file.with_name(self._storage_file.name + ".tmp")
        temp_file.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temp_file, self._storage_file)


class _FileLock:
    def __init__(self, lock_file: Path, timeout_s: float) -> None:
        self._lock_file = lock_file
        self._timeout_s = timeout_s
        self._fd: int | None = None

    def __enter__(self) -> "_FileLock":
        self._lock_file.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self._timeout_s
        while True:
            try:
                self._fd = os.open(
                    self._lock_file,
                    os.O_CREAT | os.O_EXCL | os.O_RDWR,
                )
                os.write(self._fd, str(os.getpid()).encode("ascii"))
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for usage lock: {self._lock_file}")
                time.sleep(0.01)

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        try:
            self._lock_file.unlink()
        except FileNotFoundError:
            pass


def _month_key(timezone_name: str) -> str:
    if timezone_name == "UTC":
        return datetime.now(UTC).strftime("%Y-%m")
    try:
        return datetime.now(ZoneInfo(timezone_name)).strftime("%Y-%m")
    except ZoneInfoNotFoundError:
        if timezone_name == "Europe/London":
            return _now_europe_london_fallback().strftime("%Y-%m")
        raise


def _now_europe_london_fallback() -> datetime:
    now_utc = datetime.now(UTC)
    start = _last_sunday_utc(now_utc.year, 3)
    end = _last_sunday_utc(now_utc.year, 10)
    if start <= now_utc < end:
        return now_utc + timedelta(hours=1)
    return now_utc


def _last_sunday_utc(year: int, month: int) -> datetime:
    day = 31
    candidate = datetime(year, month, day, 1, tzinfo=UTC)
    while candidate.weekday() != 6:
        candidate -= timedelta(days=1)
    return candidate
