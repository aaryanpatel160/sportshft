from __future__ import annotations

import http.client
import json
import os
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse


DEFAULT_LOGIN_URL = "https://identitysso-cert.betfair.com/api/certlogin"
DEFAULT_BETTING_RPC_URL = "https://api.betfair.com/exchange/betting/json-rpc/v1"
DEFAULT_STREAM_HOST = "stream-api.betfair.com"
DEFAULT_STREAM_PORT = 443


def load_env_file(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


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
class BetfairConfig:
    username: str
    password: str
    app_key: str
    cert_file: Path
    key_file: Path
    login_url: str = DEFAULT_LOGIN_URL
    betting_rpc_url: str = DEFAULT_BETTING_RPC_URL
    stream_host: str = DEFAULT_STREAM_HOST
    stream_port: int = DEFAULT_STREAM_PORT
    socket_timeout_s: float = 10.0

    @classmethod
    def from_env(cls, root: Path | None = None) -> "BetfairConfig":
        root = root or Path.cwd()
        cert_file = _resolve_path(root, _required_env("BETFAIR_CERT_FILE"))
        key_file = _resolve_path(root, _required_env("BETFAIR_KEY_FILE"))

        if not cert_file.exists():
            raise ValueError(f"Betfair certificate file does not exist: {cert_file}")
        if not key_file.exists():
            raise ValueError(f"Betfair private key file does not exist: {key_file}")

        return cls(
            username=_required_env("BETFAIR_USERNAME"),
            password=_required_env("BETFAIR_PASSWORD"),
            app_key=_required_env("BETFAIR_APP_KEY"),
            cert_file=cert_file,
            key_file=key_file,
            login_url=os.environ.get("BETFAIR_LOGIN_URL", DEFAULT_LOGIN_URL).strip()
            or DEFAULT_LOGIN_URL,
            betting_rpc_url=os.environ.get(
                "BETFAIR_BETTING_RPC_URL", DEFAULT_BETTING_RPC_URL
            ).strip()
            or DEFAULT_BETTING_RPC_URL,
            stream_host=os.environ.get("BETFAIR_STREAM_HOST", DEFAULT_STREAM_HOST).strip()
            or DEFAULT_STREAM_HOST,
            stream_port=int(os.environ.get("BETFAIR_STREAM_PORT", DEFAULT_STREAM_PORT)),
            socket_timeout_s=float(os.environ.get("BETFAIR_SOCKET_TIMEOUT_S", "10")),
        )


class BetfairLoginClient:
    def __init__(self, config: BetfairConfig) -> None:
        self._config = config

    def login(self) -> str:
        parsed = urlparse(self._config.login_url)
        if parsed.scheme != "https":
            raise ValueError("BETFAIR_LOGIN_URL must use https")
        if not parsed.hostname:
            raise ValueError("BETFAIR_LOGIN_URL must include a hostname")

        body = urlencode(
            {
                "username": self._config.username,
                "password": self._config.password,
            }
        )
        headers = {
            "X-Application": self._config.app_key,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }

        context = ssl.create_default_context()
        context.load_cert_chain(
            certfile=str(self._config.cert_file),
            keyfile=str(self._config.key_file),
        )

        conn = http.client.HTTPSConnection(
            parsed.hostname,
            parsed.port or 443,
            timeout=self._config.socket_timeout_s,
            context=context,
        )
        try:
            conn.request("POST", parsed.path or "/api/certlogin", body=body, headers=headers)
            response = conn.getresponse()
            payload = response.read().decode("utf-8")
        finally:
            conn.close()

        if response.status != 200:
            raise ValueError(f"Betfair login returned HTTP {response.status}")

        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("Betfair login returned invalid JSON") from exc

        if data.get("loginStatus") != "SUCCESS":
            status = data.get("loginStatus", "UNKNOWN")
            raise ValueError(f"Betfair login failed: {status}")

        token = data.get("sessionToken")
        if not isinstance(token, str) or not token:
            raise ValueError("Betfair login succeeded but returned no sessionToken")

        return token


class BetfairApiClient:
    def __init__(self, config: BetfairConfig) -> None:
        self._config = config

    def list_market_catalogue(
        self, session_token: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        result = self._json_rpc(session_token, "SportsAPING/v1.0/listMarketCatalogue", params)
        if not isinstance(result, list):
            raise ValueError(f"Unexpected listMarketCatalogue result: {result!r}")
        return result

    def find_next_horse_racing_win_market(self, session_token: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        params = {
            "filter": {
                "eventTypeIds": ["7"],
                "marketTypeCodes": ["WIN"],
                "marketStartTime": {
                    "from": now.isoformat().replace("+00:00", "Z"),
                    "to": (now + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
                },
            },
            "marketProjection": ["EVENT", "RUNNER_DESCRIPTION", "MARKET_START_TIME"],
            "sort": "FIRST_TO_START",
            "maxResults": "1",
        }
        markets = self.list_market_catalogue(session_token, params)
        if not markets:
            raise ValueError("No horse racing WIN markets found in the next 24 hours")
        return markets[0]

    def _json_rpc(
        self, session_token: str, method: str, params: dict[str, Any]
    ) -> Any:
        parsed = urlparse(self._config.betting_rpc_url)
        if parsed.scheme != "https":
            raise ValueError("BETFAIR_BETTING_RPC_URL must use https")
        if not parsed.hostname:
            raise ValueError("BETFAIR_BETTING_RPC_URL must include a hostname")

        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        }
        body = json.dumps(request, separators=(",", ":")).encode("utf-8")
        headers = {
            "X-Application": self._config.app_key,
            "X-Authentication": session_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        conn = http.client.HTTPSConnection(
            parsed.hostname,
            parsed.port or 443,
            timeout=self._config.socket_timeout_s,
        )
        try:
            conn.request("POST", parsed.path or "/exchange/betting/json-rpc/v1", body, headers)
            response = conn.getresponse()
            payload = response.read().decode("utf-8")
        finally:
            conn.close()

        if response.status != 200:
            raise ValueError(f"Betfair betting API returned HTTP {response.status}")

        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("Betfair betting API returned invalid JSON") from exc

        if "error" in data:
            raise ValueError(f"Betfair betting API error: {data['error']}")
        return data.get("result")
