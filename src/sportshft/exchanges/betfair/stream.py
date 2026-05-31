from __future__ import annotations

import json
import socket
import ssl
from typing import Any, Iterable

from sportshft.exchanges.betfair.client import BetfairConfig, BetfairLoginClient


class BetfairStreamClient:
    def __init__(self, config: BetfairConfig) -> None:
        self._config = config
        self._login_client = BetfairLoginClient(config)

    def login(self) -> str:
        return self._login_client.login()

    def authenticate_stream(self, session_token: str) -> dict[str, Any]:
        with self.open_stream(session_token) as stream:
            return {
                "connectionId": stream.connection_id,
                "status": stream.auth_status,
            }

    def open_stream(self, session_token: str) -> "BetfairStreamConnection":
        context = ssl.create_default_context()
        raw_socket = socket.create_connection(
            (self._config.stream_host, self._config.stream_port),
            timeout=self._config.socket_timeout_s,
        )
        raw_socket.settimeout(self._config.socket_timeout_s)
        sock = context.wrap_socket(raw_socket, server_hostname=self._config.stream_host)

        try:
            stream = BetfairStreamConnection(sock)
            connection_msg = stream.read_message()
            if connection_msg.get("op") != "connection":
                raise ValueError(f"Unexpected stream greeting: {connection_msg}")

            stream.send_message(
                {
                    "op": "authentication",
                    "id": 1,
                    "appKey": self._config.app_key,
                    "session": session_token,
                }
            )

            auth_msg = stream.read_message()
            if auth_msg.get("statusCode") != "SUCCESS":
                error_code = auth_msg.get("errorCode", "UNKNOWN")
                error_message = auth_msg.get("errorMessage", "")
                raise ValueError(
                    f"Betfair stream authentication failed: {error_code} {error_message}"
                )

            stream.connection_id = _str_or_none(connection_msg.get("connectionId"))
            stream.auth_status = auth_msg
            return stream
        except Exception:
            sock.close()
            raise


class BetfairStreamConnection:
    def __init__(self, sock: ssl.SSLSocket) -> None:
        self._sock = sock
        self._recv_buffer = bytearray()
        self.connection_id: str | None = None
        self.auth_status: dict[str, Any] = {}

    def __enter__(self) -> "BetfairStreamConnection":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        self._sock.close()

    def send_message(self, message: dict[str, Any]) -> None:
        wire = json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\r\n"
        self._sock.sendall(wire)

    def read_message(self) -> dict[str, Any]:
        line = self._read_line()
        try:
            data = json.loads(line.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Stream returned invalid JSON line: {line!r}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Stream returned non-object JSON line: {data!r}")
        return data

    def subscribe_to_market(
        self,
        market_id: str,
        *,
        request_id: int = 2,
        fields: Iterable[str] = (
            "EX_BEST_OFFERS",
            "EX_LTP",
            "EX_MARKET_DEF",
            "EX_TRADED",
        ),
        ladder_levels: int = 3,
    ) -> None:
        self.send_message(
            {
                "op": "marketSubscription",
                "id": request_id,
                "marketFilter": {"marketIds": [market_id]},
                "marketDataFilter": {
                    "fields": list(fields),
                    "ladderLevels": ladder_levels,
                },
            }
        )

    def _read_line(self) -> bytes:
        while True:
            delimiter_at = self._recv_buffer.find(b"\r\n")
            if delimiter_at >= 0:
                line = bytes(self._recv_buffer[:delimiter_at])
                del self._recv_buffer[: delimiter_at + 2]
                return line

            chunk = self._sock.recv(65536)
            if not chunk:
                raise ValueError("Stream socket closed before a complete JSON line arrived")
            self._recv_buffer.extend(chunk)


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None
