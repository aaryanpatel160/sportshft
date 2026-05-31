from __future__ import annotations

import gzip
import http.client
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from sportshft.core.usage_limits import MonthlyUsageCounter, MonthlyUsageSnapshot


DEFAULT_LOGIN_URL = "https://api.matchbook.com/bpapi/rest/security/session"
DEFAULT_REST_URL = "https://api.matchbook.com/edge/rest"
DEFAULT_USER_AGENT = "sportshft-matchbook/0.1"
DEFAULT_MONTHLY_GET_LIMIT = 1_000_000
DEFAULT_USAGE_FILE = ".usage/matchbook_usage.json"
DEFAULT_USAGE_TIMEZONE = "Europe/London"


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _resolve_path(root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    return path.resolve()


@dataclass(frozen=True, slots=True)
class MatchbookConfig:
    username: str
    password: str
    login_url: str = DEFAULT_LOGIN_URL
    rest_url: str = DEFAULT_REST_URL
    user_agent: str = DEFAULT_USER_AGENT
    currency: str | None = None
    odds_type: str = "DECIMAL"
    exchange_type: str = "back-lay"
    price_depth: int = 3
    price_mode: str = "expanded"
    minimum_liquidity: float | None = None
    accept_gzip: bool = True
    socket_timeout_s: float = 10.0
    monthly_get_limit: int | None = DEFAULT_MONTHLY_GET_LIMIT
    usage_file: Path = Path(DEFAULT_USAGE_FILE)
    usage_timezone: str = DEFAULT_USAGE_TIMEZONE
    usage_lock_timeout_s: float = 5.0

    @classmethod
    def from_env(cls, root: Path | None = None) -> "MatchbookConfig":
        root = root or Path.cwd()
        minimum_liquidity = os.environ.get("MATCHBOOK_MINIMUM_LIQUIDITY", "").strip()
        monthly_get_limit = os.environ.get("MATCHBOOK_MONTHLY_GET_LIMIT", "").strip()
        return cls(
            username=_required_env("MATCHBOOK_USERNAME"),
            password=_required_env("MATCHBOOK_PASSWORD"),
            login_url=os.environ.get("MATCHBOOK_LOGIN_URL", DEFAULT_LOGIN_URL).strip()
            or DEFAULT_LOGIN_URL,
            rest_url=os.environ.get("MATCHBOOK_REST_URL", DEFAULT_REST_URL).strip()
            or DEFAULT_REST_URL,
            user_agent=os.environ.get("MATCHBOOK_USER_AGENT", DEFAULT_USER_AGENT).strip()
            or DEFAULT_USER_AGENT,
            currency=os.environ.get("MATCHBOOK_CURRENCY", "").strip() or None,
            odds_type=os.environ.get("MATCHBOOK_ODDS_TYPE", "DECIMAL").strip() or "DECIMAL",
            exchange_type=os.environ.get("MATCHBOOK_EXCHANGE_TYPE", "back-lay").strip()
            or "back-lay",
            price_depth=int(os.environ.get("MATCHBOOK_PRICE_DEPTH", "3")),
            price_mode=os.environ.get("MATCHBOOK_PRICE_MODE", "expanded").strip()
            or "expanded",
            minimum_liquidity=float(minimum_liquidity)
            if minimum_liquidity
            else None,
            accept_gzip=os.environ.get("MATCHBOOK_ACCEPT_GZIP", "1").strip()
            not in {"0", "false", "False", "no", "NO"},
            socket_timeout_s=float(os.environ.get("MATCHBOOK_SOCKET_TIMEOUT_S", "10")),
            monthly_get_limit=int(monthly_get_limit)
            if monthly_get_limit
            else DEFAULT_MONTHLY_GET_LIMIT,
            usage_file=_resolve_path(
                root,
                os.environ.get("MATCHBOOK_USAGE_FILE", DEFAULT_USAGE_FILE).strip()
                or DEFAULT_USAGE_FILE,
            ),
            usage_timezone=os.environ.get(
                "MATCHBOOK_USAGE_TIMEZONE", DEFAULT_USAGE_TIMEZONE
            ).strip()
            or DEFAULT_USAGE_TIMEZONE,
            usage_lock_timeout_s=float(
                os.environ.get("MATCHBOOK_USAGE_LOCK_TIMEOUT_S", "5")
            ),
        )


@dataclass(frozen=True, slots=True)
class MatchbookSession:
    token: str
    user_id: int | None
    raw: dict[str, Any]


class MatchbookClient:
    def __init__(self, config: MatchbookConfig) -> None:
        self._config = config
        self._monthly_get_counter = (
            MonthlyUsageCounter(
                scope="matchbook_get",
                limit=config.monthly_get_limit,
                storage_file=config.usage_file,
                timezone_name=config.usage_timezone,
                lock_timeout_s=config.usage_lock_timeout_s,
            )
            if config.monthly_get_limit is not None
            else None
        )

    def monthly_get_usage(self) -> MonthlyUsageSnapshot | None:
        if self._monthly_get_counter is None:
            return None
        return self._monthly_get_counter.snapshot()

    def login(self) -> MatchbookSession:
        data, headers = self._request(
            "POST",
            self._config.login_url,
            body={
                "username": self._config.username,
                "password": self._config.password,
            },
            include_session=False,
        )
        if not isinstance(data, dict):
            raise ValueError(f"Matchbook login returned unexpected JSON: {data!r}")

        token = _str_or_none(data.get("session-token"))
        if not token:
            token = _session_token_from_cookie(headers.get("set-cookie"))
        if not token:
            raise ValueError("Matchbook login succeeded but returned no session-token")

        user_id = data.get("user-id")
        return MatchbookSession(
            token=token,
            user_id=user_id if isinstance(user_id, int) else None,
            raw=data,
        )

    def get_session(self, session_token: str) -> dict[str, Any]:
        data, _headers = self._get_security("session", session_token)
        if not isinstance(data, dict):
            raise ValueError(f"Matchbook session returned unexpected JSON: {data!r}")
        return data

    def list_events(
        self,
        session_token: str | None = None,
        *,
        offset: int = 0,
        per_page: int = 20,
        states: str = "open,suspended",
        sport_ids: str | None = None,
        include_prices: bool = False,
        markets_limit: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "offset": offset,
            "per-page": per_page,
            "states": states,
            "include-prices": _bool_param(include_prices),
            "price-depth": self._config.price_depth,
            "price-mode": self._config.price_mode,
            "exchange-type": self._config.exchange_type,
            "odds-type": self._config.odds_type,
            "include-event-participants": "false",
            "exclude-mirrored-prices": "false",
        }
        if sport_ids:
            params["sport-ids"] = sport_ids
        if markets_limit is not None:
            params["markets-limit"] = markets_limit
        self._add_optional_price_params(params)

        data = self._get_rest("events", session_token, params)
        events = data.get("events") if isinstance(data, dict) else None
        if not isinstance(events, list):
            raise ValueError(f"Matchbook events returned unexpected JSON: {data!r}")
        return [event for event in events if isinstance(event, dict)]

    def get_event(
        self,
        event_id: int | str,
        session_token: str | None = None,
        *,
        include_prices: bool = False,
        markets_limit: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "include-prices": _bool_param(include_prices),
            "price-depth": self._config.price_depth,
            "price-mode": self._config.price_mode,
            "exchange-type": self._config.exchange_type,
            "odds-type": self._config.odds_type,
            "include-event-participants": "false",
            "exclude-mirrored-prices": "false",
        }
        if markets_limit is not None:
            params["markets-limit"] = markets_limit
        self._add_optional_price_params(params)

        data = self._get_rest(f"events/{event_id}", session_token, params)
        if not isinstance(data, dict):
            raise ValueError(f"Matchbook event returned unexpected JSON: {data!r}")
        return data

    def get_market(
        self,
        event_id: int | str,
        market_id: int | str,
        session_token: str | None = None,
        *,
        include_prices: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "include-prices": _bool_param(include_prices),
            "price-depth": self._config.price_depth,
            "price-mode": self._config.price_mode,
            "exchange-type": self._config.exchange_type,
            "odds-type": self._config.odds_type,
            "exclude-mirrored-prices": "false",
        }
        self._add_optional_price_params(params)

        data = self._get_rest(
            f"events/{event_id}/markets/{market_id}",
            session_token,
            params,
        )
        if not isinstance(data, dict):
            raise ValueError(f"Matchbook market returned unexpected JSON: {data!r}")
        return data

    def get_runners(
        self,
        event_id: int | str,
        market_id: int | str,
        session_token: str | None = None,
        *,
        states: str = "open,suspended",
        include_prices: bool = True,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "states": states,
            "include-withdrawn": "true",
            "include-prices": _bool_param(include_prices),
            "price-depth": self._config.price_depth,
            "price-mode": self._config.price_mode,
            "exchange-type": self._config.exchange_type,
            "odds-type": self._config.odds_type,
            "exclude-mirrored-prices": "false",
        }
        self._add_optional_price_params(params)

        data = self._get_rest(
            f"events/{event_id}/markets/{market_id}/runners",
            session_token,
            params,
        )
        runners = data.get("runners") if isinstance(data, dict) else data
        if not isinstance(runners, list):
            raise ValueError(f"Matchbook runners returned unexpected JSON: {data!r}")
        return [runner for runner in runners if isinstance(runner, dict)]

    def find_first_open_market(
        self,
        session_token: str | None = None,
        *,
        sport_ids: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        events = self.list_events(
            session_token,
            per_page=20,
            states="open,suspended",
            sport_ids=sport_ids,
            include_prices=True,
            markets_limit=10,
        )
        for event in events:
            markets = event.get("markets")
            if not isinstance(markets, list):
                continue
            for market in markets:
                if isinstance(market, dict) and market.get("status") in {"open", "suspended"}:
                    return event, market
        raise ValueError("No open Matchbook markets found")

    def _get_security(
        self,
        path: str,
        session_token: str,
    ) -> tuple[Any, dict[str, str]]:
        url = self._config.login_url.rstrip("/").rsplit("/", 1)[0] + f"/{path}"
        return self._request("GET", url, session_token=session_token)

    def _get_rest(
        self,
        path: str,
        session_token: str | None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self._config.rest_url.rstrip('/')}/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urlencode(params)}"
        data, _headers = self._request("GET", url, session_token=session_token)
        return data

    def _add_optional_price_params(self, params: dict[str, Any]) -> None:
        if self._config.currency:
            params["currency"] = self._config.currency
        if self._config.minimum_liquidity is not None:
            params["minimum-liquidity"] = self._config.minimum_liquidity

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: dict[str, Any] | None = None,
        session_token: str | None = None,
        include_session: bool = True,
    ) -> tuple[Any, dict[str, str]]:
        parsed = urlparse(url)
        if parsed.scheme != "https":
            raise ValueError(f"Matchbook URL must use https: {url}")
        if not parsed.hostname:
            raise ValueError(f"Matchbook URL must include a hostname: {url}")

        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        headers = {
            "Accept": "application/json",
            "User-Agent": self._config.user_agent,
        }
        if self._config.accept_gzip:
            headers["Accept-Encoding"] = "gzip"
        if body is not None:
            headers["Content-Type"] = "application/json"
        if include_session and session_token:
            headers["session-token"] = session_token
            headers["Cookie"] = f"session-token={session_token}"

        encoded_body = None
        if body is not None:
            encoded_body = json.dumps(body, separators=(",", ":")).encode("utf-8")

        if method.upper() == "GET" and self._monthly_get_counter is not None:
            self._monthly_get_counter.reserve()

        conn = http.client.HTTPSConnection(
            parsed.hostname,
            parsed.port or 443,
            timeout=self._config.socket_timeout_s,
        )
        try:
            conn.request(method, path, body=encoded_body, headers=headers)
            response = conn.getresponse()
            payload = response.read()
            response_headers = {k.lower(): v for k, v in response.getheaders()}
        finally:
            conn.close()

        if response_headers.get("content-encoding", "").lower() == "gzip":
            payload = gzip.decompress(payload)
        text = payload.decode("utf-8") if payload else ""

        if response.status < 200 or response.status >= 300:
            detail = _error_detail(text)
            raise ValueError(
                f"Matchbook API returned HTTP {response.status}"
                + (f": {detail}" if detail else "")
            )

        if not text:
            return {}, response_headers
        try:
            return json.loads(text), response_headers
        except json.JSONDecodeError as exc:
            raise ValueError("Matchbook API returned invalid JSON") from exc


def _session_token_from_cookie(cookie: str | None) -> str | None:
    if not cookie:
        return None
    for part in cookie.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key.lower() == "session-token" and value:
            return value
    return None


def _error_detail(payload: str) -> str | None:
    if not payload:
        return None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return payload[:300]
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, list):
            messages: list[str] = []
            for error in errors:
                if isinstance(error, dict) and isinstance(error.get("messages"), list):
                    messages.extend(str(message) for message in error["messages"])
            if messages:
                return "; ".join(messages)
    return str(data)[:300]


def _bool_param(value: bool) -> str:
    return "true" if value else "false"


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None
