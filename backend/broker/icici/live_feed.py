"""Live ICICI Direct prices over the Breeze WebSocket feed. READ-ONLY: it only listens to prices.

This is the feed that breeze-connect's `ws_connect()` / `subscribe_feeds()` use, spoken directly so the SDK (which
downloads its contract file on every import) is not needed:
  * Socket.IO client to https://livestream.icicidirect.com, auth {"user": user ID, "token": session key}. Both come
    from the day's session token, which is base64 of "user_id:session_key".
  * emit "join" with stock tokens: "4.1!NIFTY 50" for the NIFTY index, "4.1!<token>" for an NFO contract (the
    token is in ICICI's security master, FONSEScripMaster.txt). "leave" stops a token.
  * every tick arrives as a "stock" event: [stock token, open, last, high, low, change %, ..., last trade time
    (epoch seconds), previous close].

One LiveFeed follows a set of contracts named by contract_key(); the page asks snapshot() every second. It needs
that day's ICICI login, and it closes itself when nobody has asked for prices for a while.
"""
from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import threading
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

from broker.icici.breeze_client import IciciError, _number

LIVE_URL = "https://livestream.icicidirect.com"
MASTER_URL = "https://directlink.icicidirect.com/NewSecurityMaster/SecurityMaster.zip"
MASTER_FILE = "FONSEScripMaster.txt"
# ICICI stock code -> the index name the live feed uses. ("NIFTY 50" checked live on 22 Dec 2026.)
INDEX_NAMES = {"NIFTY": "NIFTY 50", "CNXBAN": "NIFTY BANK"}
IST = timezone(timedelta(hours=5, minutes=30))
IDLE_SECONDS = 120          # close the socket when no page has asked for prices this long
RETRY_SECONDS = 5


def stream_login(session_token: str) -> tuple[str, str]:
    """(user ID, session key) for the feed's auth, out of the session token customer_details() returned."""
    try:
        user, key = base64.b64decode(session_token.encode("ascii"), validate=True).decode("ascii").split(":", 1)
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise IciciError("The ICICI session token cannot be used for live prices. Log in at ICICI Direct again.") from exc
    if not user or not key:
        raise IciciError("The ICICI session token cannot be used for live prices. Log in at ICICI Direct again.")
    return user, key


def _strike_text(strike: Any) -> str:
    value = _number(strike)
    return str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")


def _kind(right: str) -> str:
    text = str(right or "").strip().lower()
    return "CE" if text in ("call", "ce", "c") else "PE" if text in ("put", "pe", "p") else "FUT"


def contract_key(symbol: str, expiry: str, strike: Any, right: str) -> str:
    """One name for a contract on both sides: "NIFTY|2026-12-22|25500|CE", "NIFTY|2026-12-29|0|FUT"."""
    kind = _kind(right)
    return f"{symbol.strip().upper()}|{expiry}|{'0' if kind == 'FUT' else _strike_text(strike)}|{kind}"


def spot_key(symbol: str) -> str:
    return f"{symbol.strip().upper()}|spot"


def read_master(text: str) -> dict[str, str]:
    """contract_key -> stock token, for every option and future in FONSEScripMaster.txt."""
    tokens: dict[str, str] = {}
    for row in csv.DictReader(io.StringIO(text)):
        series = str(row.get("Series") or "").strip().upper()
        if series not in ("OPTION", "FUTURE"):
            continue
        try:
            expiry = datetime.strptime(str(row.get("ExpiryDate") or "").strip(), "%d-%b-%Y").date().isoformat()
        except ValueError:
            continue
        right = str(row.get("OptionType") or "") if series == "OPTION" else "FUT"
        token = str(row.get("Token") or "").strip()
        if token:
            tokens[contract_key(str(row.get("ShortName") or ""), expiry, row.get("StrikePrice"), right)] = token
    return tokens


class ContractTokens:
    """The F&O tokens of the day, downloaded once a day and kept in `folder` (about 2.5 MB to download)."""

    def __init__(self, folder: Path, fetch: Callable[[], bytes] | None = None) -> None:
        self.folder, self._fetch = Path(folder), fetch or self._download
        self._lock = threading.Lock()
        self._day: str | None = None
        self._tokens: dict[str, str] = {}

    @staticmethod
    def _download() -> bytes:
        response = requests.get(MASTER_URL, timeout=60)
        response.raise_for_status()
        return response.content

    def tokens(self, today: date | None = None) -> dict[str, str]:
        day = (today or datetime.now(IST).date()).isoformat()
        with self._lock:
            if self._day == day:
                return self._tokens
            path = self.folder / f"icici_fo_tokens_{day}.json"
            try:
                tokens = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                with zipfile.ZipFile(io.BytesIO(self._fetch())) as archive:
                    tokens = read_master(archive.read(MASTER_FILE).decode("utf-8", errors="replace"))
                if not tokens:
                    raise IciciError("ICICI's security master had no F&O contracts")
                self.folder.mkdir(parents=True, exist_ok=True)
                for old in self.folder.glob("icici_fo_tokens_*.json"):
                    old.unlink(missing_ok=True)
                path.write_text(json.dumps(tokens), encoding="utf-8")
            self._day, self._tokens = day, tokens
            return tokens


def parse_tick(data: Any) -> dict[str, Any] | None:
    """A "stock" event -> {stream, ltp, open, high, low, changePercent, previousClose, time}; None if not a quote."""
    if not isinstance(data, (list, tuple)) or len(data) < 6 or not isinstance(data[0], str) or "!" not in data[0]:
        return None
    ltp = _number(data[2])
    if not ltp:
        return None
    traded = _number(data[-2]) if len(data) >= 8 else 0.0
    return {
        "stream": data[0],
        "ltp": ltp, "open": _number(data[1]), "high": _number(data[3]), "low": _number(data[4]),
        "changePercent": _number(data[5]),
        "previousClose": _number(data[-1]) if len(data) >= 8 else 0.0,
        "time": datetime.fromtimestamp(traded, IST).isoformat(timespec="seconds") if traded > 1e9 else "",
    }


def _socket_client() -> Any:
    import socketio     # python-socketio[client]; only needed once live prices are asked for

    return socketio.Client(reconnection=False, logger=False, engineio_logger=False)


class LiveFeed:
    """One Breeze WebSocket for the dashboard. watch() names the contracts to follow; snapshot() gives their ticks."""

    def __init__(self, session_token: str, contracts: ContractTokens, *, client_factory: Callable[[], Any] = _socket_client,
                 idle_seconds: float = IDLE_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self.session_token = session_token
        self._contracts, self._client_factory = contracts, client_factory
        self._idle, self._clock = idle_seconds, clock
        self._lock = threading.Lock()
        self._wanted: dict[str, dict[str, Any]] = {}      # key -> {"symbol", "expiry", "strike", "right"} or {"spot"}
        self._streams: dict[str, str] = {}                # stock token ("4.1!58588") -> key
        self._joined: set[str] = set()
        self._ticks: dict[str, dict[str, Any]] = {}       # key -> latest tick
        self._client: Any = None
        self._connected = False
        self._error: str | None = None
        self._asked = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- what the dashboard calls -------------------------------------------------------------------------
    def watch_spot(self, symbol: str) -> str:
        key = spot_key(symbol)
        with self._lock:
            self._wanted.setdefault(key, {"spot": symbol.strip().upper()})
        self._start()
        return key

    def watch_contract(self, symbol: str, expiry: str, strike: Any, right: str) -> str:
        key = contract_key(symbol, expiry, strike, right)
        with self._lock:
            self._wanted.setdefault(key, {"symbol": symbol, "expiry": expiry, "strike": strike, "right": right})
        self._start()
        return key

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._asked = self._clock()
            return {"connected": self._connected, "error": self._error, "ticks": dict(self._ticks),
                    "following": len(self._joined), "wanted": len(self._wanted)}

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stop(self) -> None:
        self._stop.set()
        self._disconnect()

    # ---- the background thread ----------------------------------------------------------------------------
    def _start(self) -> None:
        with self._lock:
            self._asked = self._clock()
            if self.running or self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._run, name="icici-live-feed", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                idle = self._clock() - self._asked > self._idle
            if idle:
                self.stop()
                break
            if not self._connected:
                if not self._connect():
                    self._stop.wait(RETRY_SECONDS)
                    continue
            self._join_new()
            self._stop.wait(1.0)
        self._disconnect()

    def _connect(self) -> bool:
        self._disconnect()
        try:
            user, key = stream_login(self.session_token)
            client = self._client_factory()
            client.on("stock", self._on_tick)
            client.on("disconnect", self._on_disconnect)
            client.connect(LIVE_URL, headers={"User-Agent": "python-socketio[client]/socket"},
                           auth={"user": user, "token": key}, transports="websocket", wait_timeout=10)
        except Exception as exc:        # noqa: BLE001 - any failure is shown on the page and retried
            with self._lock:
                self._connected, self._error = False, f"ICICI live prices: {exc}"
            return False
        with self._lock:
            self._client, self._connected, self._error = client, True, None
            self._joined = set()        # a new socket has joined nothing yet
        return True

    def _disconnect(self) -> None:
        with self._lock:
            client, self._client, self._connected = self._client, None, False
        if client is not None:
            try:
                client.disconnect()
            except Exception:           # noqa: BLE001 - already gone
                pass

    def _on_disconnect(self, *_: Any) -> None:
        with self._lock:
            self._connected = False
            if not self._stop.is_set():
                self._error = "ICICI live prices disconnected; reconnecting"

    def _on_tick(self, data: Any) -> None:
        tick = parse_tick(data)
        if tick is None:
            return
        tick["receivedAt"] = datetime.now(IST).isoformat(timespec="seconds")
        with self._lock:
            key = self._streams.get(tick["stream"])
            if key:
                self._ticks[key] = tick

    def _stream_of(self, key: str, want: dict[str, Any]) -> str | None:
        if "spot" in want:
            name = INDEX_NAMES.get(want["spot"])
            return f"4.1!{name}" if name else None
        token = self._contracts.tokens().get(key)
        return f"4.1!{token}" if token else None

    def _join_new(self) -> None:
        """Join every wanted contract the socket has not joined yet (all of them after a reconnect)."""
        with self._lock:
            known = {key: stream for stream, key in self._streams.items()}
            pending = [(key, want, known.get(key)) for key, want in self._wanted.items()
                       if known.get(key) not in self._joined]
            client = self._client
        if not pending or client is None:
            return
        streams, missing = [], []
        for key, want, stream in pending:
            if stream is None:
                try:
                    stream = self._stream_of(key, want)
                except (IciciError, requests.RequestException, OSError, zipfile.BadZipFile, KeyError) as exc:
                    with self._lock:
                        self._error = f"ICICI contract list: {exc}"
                    return
            if stream:
                streams.append(stream)
                with self._lock:
                    self._streams[stream] = key
            else:
                missing.append(key)
        if streams:
            try:
                client.emit("join", streams)
            except Exception as exc:     # noqa: BLE001
                with self._lock:
                    self._connected, self._error = False, f"ICICI live prices: {exc}"
                return
        with self._lock:
            self._joined.update(streams)
            if missing:
                # not in ICICI's list: drop it so it is not looked up every second; the page keeps the REST price
                for key in missing:
                    self._wanted.pop(key, None)
                self._error = f"No live price for {', '.join(missing)}"


def follow(feed: LiveFeed | None, session_token: str, contracts: ContractTokens) -> LiveFeed:
    """The feed to use for this session token: the running one, or a new one (a new day's login replaces it)."""
    if feed is not None and feed.session_token == session_token and not feed._stop.is_set():
        return feed
    if feed is not None:
        feed.stop()
    return LiveFeed(session_token, contracts)
