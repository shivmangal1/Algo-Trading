import asyncio
from collections import deque
import json
import os
import queue
import struct
import threading
import time
from datetime import datetime, time as datetime_time
from typing import Any
from zoneinfo import ZoneInfo

import websockets
import requests
from dotenv import load_dotenv

# -------------------------dotenv-config-------------------------------
load_dotenv()

api_key = os.getenv("ZERODHA_API_KEY", "")
access_token = os.getenv("ZERODHA_ACCESS_TOKEN", "")
instrument_tokens = [
    int(token.strip())
    for token in os.getenv("ZERODHA_WS_TOKENS", "256265,260105").split(",")
    if token.strip()
]
mode = os.getenv("ZERODHA_WS_MODE", "full")  # ltp, quote, full

ws_url = f"wss://ws.kite.trade?api_key={api_key}&access_token={access_token}"

MODE_LTP = "ltp"
MODE_QUOTE = "quote"
MODE_FULL = "full"
QUOTE_PACKET_LENGTHS = {8, 28, 32, 44, 184}
VALID_MODES = {MODE_LTP, MODE_QUOTE, MODE_FULL}
EXCHANGE_TZ = ZoneInfo(os.getenv("SHIV_EXCHANGE_TIMEZONE", "Asia/Kolkata"))
MARKET_OPEN = datetime_time(9, 15)
MARKET_CLOSE = datetime_time(15, 30)


def _market_is_open(now: datetime | None = None) -> bool:
    exchange_now = now.astimezone(EXCHANGE_TZ) if now else datetime.now(EXCHANGE_TZ)
    return exchange_now.weekday() < 5 and MARKET_OPEN <= exchange_now.time() <= MARKET_CLOSE


def read_int16(packet, start):
    return struct.unpack(">H", packet[start:start + 2])[0]


def read_int32(packet, start, signed=False):
    return int.from_bytes(packet[start:start + 4], byteorder="big", signed=signed)


def parse_depth(packet):
    bids = []
    offers = []
    depth_data = packet[64:184]

    for index in range(10):
        offset = index * 12
        entry = {
            "quantity": read_int32(depth_data, offset),
            "price": read_int32(depth_data, offset + 4) / 100,
            "orders": read_int16(depth_data, offset + 8),
        }

        if index < 5:
            bids.append(entry)
        else:
            offers.append(entry)

    return {"buy": bids, "sell": offers}


def parse_index_packet(packet):
    packet_length = len(packet)
    tick = {
        "instrument_token": read_int32(packet, 0),
        "last_price": read_int32(packet, 4, signed=True) / 100,
        "high": read_int32(packet, 8, signed=True) / 100,
        "low": read_int32(packet, 12, signed=True) / 100,
        "open": read_int32(packet, 16, signed=True) / 100,
        "close": read_int32(packet, 20, signed=True) / 100,
    }

    if packet_length >= 28:
        tick["change"] = read_int32(packet, 24, signed=True) / 100

    if packet_length == 32:
        tick["exchange_timestamp"] = datetime.fromtimestamp(read_int32(packet, 28))

    return tick


def parse_quote_packet(packet):
    packet_length = len(packet)
    tick = {
        "instrument_token": read_int32(packet, 0),
        "last_price": read_int32(packet, 4, signed=True) / 100,
    }

    if packet_length == 8:
        return tick

    tick.update(
        {
            "last_traded_quantity": read_int32(packet, 8),
            "average_traded_price": read_int32(packet, 12, signed=True) / 100,
            "volume_traded": read_int32(packet, 16),
            "total_buy_quantity": read_int32(packet, 20),
            "total_sell_quantity": read_int32(packet, 24),
            "open": read_int32(packet, 28, signed=True) / 100,
            "high": read_int32(packet, 32, signed=True) / 100,
            "low": read_int32(packet, 36, signed=True) / 100,
            "close": read_int32(packet, 40, signed=True) / 100,
        }
    )

    if packet_length == 44:
        return tick

    tick.update(
        {
            "last_traded_timestamp": datetime.fromtimestamp(read_int32(packet, 44)),
            "open_interest": read_int32(packet, 48),
            "oi_day_high": read_int32(packet, 52),
            "oi_day_low": read_int32(packet, 56),
            "exchange_timestamp": datetime.fromtimestamp(read_int32(packet, 60)),
        }
    )

    if packet_length == 184:
        tick["depth"] = parse_depth(packet)

    return tick


def parse_binary_message(message):
    if len(message) < 2:
        return []

    packet_count = read_int16(message, 0)
    cursor = 2
    ticks = []

    for _ in range(packet_count):
        packet_length = read_int16(message, cursor)
        cursor += 2
        packet = message[cursor:cursor + packet_length]
        cursor += packet_length

        if packet_length not in QUOTE_PACKET_LENGTHS:
            continue

        if packet_length in {28, 32}:
            ticks.append(parse_index_packet(packet))
        else:
            ticks.append(parse_quote_packet(packet))

    return ticks


async def subscribe_feed(websocket):
    if not instrument_tokens:
        raise ValueError("Set ZERODHA_WS_TOKENS with one or more instrument tokens")
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported Zerodha websocket mode: {mode}")

    subscribe_message = {"a": "subscribe", "v": instrument_tokens}
    mode_message = {"a": "mode", "v": [mode, instrument_tokens]}

    await websocket.send(json.dumps(subscribe_message))
    await websocket.send(json.dumps(mode_message))


async def fetch_market_data():
    async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as websocket:
        print("Connection established")
        await subscribe_feed(websocket)
        print(f"Subscribed tokens: {instrument_tokens} with mode={mode}")

        while True:
            message = await websocket.recv()

            if isinstance(message, bytes):
                if len(message) == 1:
                    continue

                ticks = parse_binary_message(message)
                for tick in ticks:
                    print(json.dumps(tick, default=str))
                continue

            try:
                print(json.dumps(json.loads(message), indent=2))
            except json.JSONDecodeError:
                print(message)


class ZerodhaWebSocketLTPFeed:
    def __init__(
        self,
        tokens: list[int],
        feed_mode: str = MODE_LTP,
        reconnect_delay: float = 3.0,
        api_key_override: str | None = None,
        access_token_override: str | None = None,
        tick_callback: Any | None = None,
        tick_history_seconds: float = 120.0,
        silent_timeout: float | None = None,
    ) -> None:
        self.tokens = sorted({int(token) for token in tokens if token})
        self.feed_mode = feed_mode if feed_mode in VALID_MODES else MODE_LTP
        self.reconnect_delay = reconnect_delay
        self.api_key = (api_key_override or api_key or "").strip()
        self.access_token = (access_token_override or access_token or "").strip()
        self.ws_url = (
            f"wss://ws.kite.trade?api_key={self.api_key}&access_token={self.access_token}"
            if self.api_key and self.access_token
            else ""
        )
        self.tick_callback = tick_callback
        self.tick_history_seconds = max(float(tick_history_seconds), 1.0)
        configured_silent_timeout = silent_timeout or os.getenv("ZERODHA_WS_SILENT_TIMEOUT", "15")
        self.silent_timeout = max(float(configured_silent_timeout), 5.0)
        self._ticks: dict[int, dict[str, Any]] = {}
        self._tick_history: dict[int, deque[dict[str, Any]]] = {token: deque() for token in self.tokens}
        self._lock = threading.Lock()
        self._tokens_lock = threading.Lock()
        self._subscription_commands: queue.Queue[tuple[str, list[int]]] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._connected = threading.Event()
        self._last_error: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="zerodha-ltp-ws", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._connected.clear()

    def add_tokens(self, tokens: list[int]) -> None:
        requested = {int(token) for token in tokens if token}
        if not requested:
            return
        with self._tokens_lock:
            existing = set(self.tokens)
            added = sorted(requested - existing)
            if not added:
                return
            self.tokens = sorted(existing | requested)
        with self._lock:
            for token in added:
                self._tick_history.setdefault(token, deque())
        self._subscription_commands.put(("subscribe", added))

    def remove_tokens(self, tokens: list[int]) -> None:
        requested = {int(token) for token in tokens if token}
        if not requested:
            return
        with self._tokens_lock:
            existing = set(self.tokens)
            removed = sorted(existing & requested)
            if not removed:
                return
            self.tokens = sorted(existing - requested)
        self._subscription_commands.put(("unsubscribe", removed))

    def wait_connected(self, timeout: float = 5.0) -> bool:
        return self._connected.wait(timeout)

    def get_ltp(self, token: str | int | None, max_age_seconds: float = 10.0) -> float | None:
        if token is None:
            return None
        now = time.time()
        with self._lock:
            tick = self._ticks.get(int(token))
            if not tick:
                return None
            if now - float(tick.get("_received_at") or 0.0) > max_age_seconds:
                return None
            ltp = tick.get("last_price")
            return float(ltp) if ltp is not None else None

    def latest_tick(self, token: str | int | None) -> dict[str, Any] | None:
        if token is None:
            return None
        with self._lock:
            tick = self._ticks.get(int(token))
            return dict(tick) if tick else None

    def ticks_since(self, token: str | int | None, received_at: float) -> list[dict[str, Any]]:
        if token is None:
            return []
        with self._lock:
            history = self._tick_history.get(int(token), ())
            return [dict(tick) for tick in history if float(tick.get("_received_at") or 0.0) >= received_at]

    def recent_ticks(self, token: str | int | None, limit: int = 150) -> list[dict[str, Any]]:
        normalized_limit = max(int(limit), 0)
        if token is None or normalized_limit == 0:
            return []
        with self._lock:
            history = self._tick_history.get(int(token), ())
            return [dict(tick) for tick in list(history)[-normalized_limit:]]

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            try:
                asyncio.run(self._consume())
            except Exception as exc:
                self._last_error = str(exc)
                self._connected.clear()
                if self._stop.wait(self.reconnect_delay):
                    break

    def _raise_if_silent(
        self,
        connection_started: float,
        last_tick_at: float | None,
        *,
        monotonic_now: float | None = None,
        exchange_now: datetime | None = None,
    ) -> None:
        if not _market_is_open(exchange_now):
            return
        current = time.monotonic() if monotonic_now is None else monotonic_now
        reference = last_tick_at if last_tick_at is not None else connection_started
        if current - reference >= self.silent_timeout:
            self._connected.clear()
            raise RuntimeError(
                f"Zerodha websocket received no ticks for {self.silent_timeout:g} seconds; reconnecting"
            )

    def _store_ticks(self, ticks: list[dict[str, Any]], received_at: float) -> None:
        callbacks: list[dict[str, Any]] = []
        with self._lock:
            for tick in ticks:
                token = tick.get("instrument_token")
                if token is None:
                    continue
                tick["_received_at"] = received_at
                normalized_token = int(token)
                self._ticks[normalized_token] = tick
                history = self._tick_history.setdefault(normalized_token, deque())
                history.append(dict(tick))
                cutoff = received_at - self.tick_history_seconds
                while history and float(history[0].get("_received_at") or 0.0) < cutoff:
                    history.popleft()
                if self.tick_callback is not None:
                    callbacks.append(dict(tick))
        if ticks:
            self._last_error = None
            self._connected.set()
        if self.tick_callback is not None:
            for tick in callbacks:
                self.tick_callback(tick)

    async def _consume(self) -> None:
        with self._tokens_lock:
            initial_tokens = list(self.tokens)
        if not initial_tokens:
            raise ValueError("No websocket instrument tokens supplied.")
        if not self.api_key or not self.access_token or not self.ws_url:
            raise ValueError("Zerodha websocket credentials missing.")

        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20) as websocket:
            while True:
                try:
                    self._subscription_commands.get_nowait()
                except queue.Empty:
                    break
            await websocket.send(json.dumps({"a": "subscribe", "v": initial_tokens}))
            await websocket.send(json.dumps({"a": "mode", "v": [self.feed_mode, initial_tokens]}))
            # A successful handshake alone does not prove that the subscription
            # is delivering data.  Report connected only after a real tick.
            self._connected.clear()
            connection_started = time.monotonic()
            last_tick_at: float | None = None

            while not self._stop.is_set():
                await self._apply_subscription_commands(websocket)
                try:
                    message = await asyncio.wait_for(websocket.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    self._raise_if_silent(connection_started, last_tick_at)
                    continue

                if isinstance(message, str):
                    try:
                        payload = json.loads(message)
                    except json.JSONDecodeError:
                        payload = None
                    if isinstance(payload, dict) and payload.get("type") == "error":
                        raise RuntimeError(str(payload.get("data") or payload.get("message") or message))
                    self._raise_if_silent(connection_started, last_tick_at)
                    continue

                if not isinstance(message, bytes) or len(message) == 1:
                    self._raise_if_silent(connection_started, last_tick_at)
                    continue

                received_at = time.time()
                ticks = parse_binary_message(message)
                if not ticks:
                    self._raise_if_silent(connection_started, last_tick_at)
                    continue
                last_tick_at = time.monotonic()
                self._store_ticks(ticks, received_at)

    async def _apply_subscription_commands(self, websocket: Any) -> None:
        while True:
            try:
                action, tokens = self._subscription_commands.get_nowait()
            except queue.Empty:
                return
            if not tokens:
                continue
            await websocket.send(json.dumps({"a": action, "v": tokens}))
            if action == "subscribe":
                await websocket.send(json.dumps({"a": "mode", "v": [self.feed_mode, tokens]}))


class SharedMarketDataFeed:
    """Process-safe client for the dashboard-owned Zerodha WebSocket."""

    def __init__(
        self,
        base_url: str,
        auth_token: str,
        broker_id: int,
        tokens: list[int],
        request_timeout: float = 1.0,
        cache_seconds: float = 0.2,
        tick_callback: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_token = auth_token
        self.broker_id = int(broker_id)
        self.tokens = sorted({int(token) for token in tokens if token})
        self.request_timeout = max(float(request_timeout), 0.1)
        self.cache_seconds = max(float(cache_seconds), 0.0)
        self.tick_callback = tick_callback
        self.http = requests.Session()
        self._snapshots: dict[int, dict[str, Any]] = {}
        self._snapshot_at: dict[int, float] = {}
        self._last_error: str | None = None
        self._stopped = False
        self._callback_received_at: dict[int, float] = {}

    def start(self) -> None:
        self._stopped = False
        if self.tokens:
            self._refresh(self.tokens[0], force=True)

    def stop(self) -> None:
        self._stopped = True
        self.http.close()

    def add_tokens(self, tokens: list[int]) -> None:
        added = sorted({int(token) for token in tokens if token} - set(self.tokens))
        self.tokens = sorted(set(self.tokens) | set(added))
        for token in added:
            self._request(token)

    def remove_tokens(self, tokens: list[int]) -> None:
        # The central connection may have other processes consuming the same
        # token, so clients deliberately leave shared subscriptions in place.
        return None

    def wait_connected(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while not self._stopped:
            if self.tokens and bool(self._refresh(self.tokens[0], force=True).get("connected")):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(min(0.2, max(deadline - time.monotonic(), 0.0)))
        return False

    def get_ltp(self, token: str | int | None, max_age_seconds: float = 10.0) -> float | None:
        if token is None:
            return None
        snapshot = self._refresh(int(token))
        tick = snapshot.get("latestTick")
        if not isinstance(tick, dict) or int(tick.get("instrument_token") or -1) != int(token):
            return None
        received_at = float(tick.get("_received_at") or 0.0)
        if time.time() - received_at > max(float(max_age_seconds), 0.0):
            return None
        ltp = tick.get("last_price")
        return float(ltp) if ltp is not None else None

    def latest_tick(self, token: str | int | None) -> dict[str, Any] | None:
        if token is None:
            return None
        tick = self._refresh(int(token)).get("latestTick")
        return dict(tick) if isinstance(tick, dict) else None

    def ticks_since(self, token: str | int | None, received_at: float) -> list[dict[str, Any]]:
        if token is None:
            return []
        snapshot = self._request(int(token), since=float(received_at))
        ticks = snapshot.get("ticks")
        # The dashboard endpoint returns newest-first for display. Trigger
        # replay must process ticks in their original chronological order.
        return [dict(tick) for tick in reversed(ticks)] if isinstance(ticks, list) else []

    @property
    def last_error(self) -> str | None:
        remote_error = next(
            (
                snapshot.get("lastError")
                for snapshot in self._snapshots.values()
                if snapshot.get("lastError")
            ),
            None,
        )
        return self._last_error or remote_error

    def _refresh(self, token: int, force: bool = False) -> dict[str, Any]:
        if self._stopped:
            return self._snapshots.get(token, {})
        last_refresh = self._snapshot_at.get(token, 0.0)
        if not force and time.monotonic() - last_refresh <= self.cache_seconds:
            return self._snapshots.get(token, {})
        return self._request(token)

    def _request(self, token: int, since: float | None = None) -> dict[str, Any]:
        callback_since = self._callback_received_at.get(token) if since is None and self.tick_callback else None
        effective_since = since if since is not None else callback_since
        params: dict[str, Any] = {
            "brokerId": self.broker_id,
            "token": int(token),
            "limit": 500 if effective_since is not None else 0,
        }
        if effective_since is not None:
            # The server's range is inclusive; advance a microsecond so the
            # last delivered websocket batch is not emitted twice.
            params["since"] = f"{effective_since + (0.000001 if callback_since is not None else 0):.6f}"
        try:
            response = self.http.get(
                self.base_url,
                params=params,
                headers={"X-Deepak-Feed-Token": self.auth_token},
                timeout=self.request_timeout,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise RuntimeError("Shared market-data service returned an invalid response")
            self._snapshots[token] = payload
            self._snapshot_at[token] = time.monotonic()
            self._last_error = None
            if since is None and self.tick_callback is not None:
                ticks = payload.get("ticks")
                chronological = list(reversed(ticks)) if isinstance(ticks, list) else []
                if not chronological and isinstance(payload.get("latestTick"), dict):
                    chronological = [payload["latestTick"]]
                for tick in chronological:
                    received_at = float(tick.get("_received_at") or 0.0)
                    if received_at <= self._callback_received_at.get(token, 0.0):
                        continue
                    self.tick_callback(dict(tick))
                if chronological:
                    newest_received_at = max(
                        float(tick.get("_received_at") or 0.0)
                        for tick in chronological
                    )
                    self._callback_received_at[token] = max(
                        newest_received_at,
                        self._callback_received_at.get(token, 0.0),
                    )
        except Exception as exc:
            self._last_error = str(exc)
        return self._snapshots.get(token, {})


# Execute the function to fetch market data
if __name__ == "__main__":
    asyncio.run(fetch_market_data())
