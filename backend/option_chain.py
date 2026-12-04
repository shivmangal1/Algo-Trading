"""Zerodha option-chain adapter.

It builds a local contract universe from Zerodha's instrument master, fetches
quotes for the underlying and selected option legs, then calculates missing
Greeks locally before returning the common response structure.
"""

import csv
import json
import os
import re
from bisect import bisect_left
from datetime import date, datetime, timedelta
from pathlib import Path
from pprint import pprint
from typing import Any, Dict, List, Optional

import requests

try:
    from unified_option_chain import backfill_missing_greeks, enrich_leg_with_calculated_greeks
except ImportError:
    import sys

    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from unified_option_chain import backfill_missing_greeks, enrich_leg_with_calculated_greeks


def load_env_file() -> None:
    """Load `.env` values so this file works when run directly."""
    project_root = Path(__file__).resolve().parents[1]  # backend/ -> project root
    env_paths = [
        project_root.parent / ".env",
        project_root / ".env",
    ]
    for env_path in env_paths:
        if not env_path.exists():
            continue

        for raw_line in env_path.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = value
        break


load_env_file()


class ZerodhaOptionChainClient:
    """Client for Zerodha instrument-master and quote APIs."""
    ROOT_URL = "https://api.kite.trade"
    INSTRUMENTS_URL = f"{ROOT_URL}/instruments"
    OPTION_SYMBOL_PATTERN = re.compile(
        r"^(?P<underlying>[A-Z0-9]+?)(?P<expiry_code>\d{2}[A-Z]{3})(?P<strike>\d+(?:\.\d+)?)(?P<option_type>CE|PE)$"
    )
    DEFAULT_EXCHANGE = "NFO"
    UNDERLYING_QUOTE_MAP = {
        "NIFTY": "NSE:NIFTY 50",
        "BANKNIFTY": "NSE:NIFTY BANK",
        "FINNIFTY": "NSE:NIFTY FIN SERVICE",
        "MIDCPNIFTY": "NSE:NIFTY MID SELECT",
        "NIFTYNXT50": "NSE:NIFTY NEXT 50",
        "SENSEX": "BSE:SENSEX",
        "BANKEX": "BSE:BANKEX",
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        access_token: Optional[str] = None,
        root_url: Optional[str] = None,
        instruments_url: Optional[str] = None,
        timeout: int = 20,
        cache_dir: Optional[Path] = None,
        cache_ttl_hours: int = 12,
        local_instruments_csv_path: Optional[str] = None,
    ) -> None:
        """Store auth settings and cache configuration for Zerodha calls."""
        self.api_key = api_key or os.getenv("ZERODHA_API_KEY") or os.getenv("KITE_API_KEY")
        self.access_token = (
            access_token or os.getenv("ZERODHA_ACCESS_TOKEN") or os.getenv("KITE_ACCESS_TOKEN")
        )
        self.root_url = (root_url or os.getenv("ZERODHA_ROOT_URL") or self.ROOT_URL).rstrip("/")
        self.instruments_url = instruments_url or os.getenv("ZERODHA_INSTRUMENTS_URL") or f"{self.root_url}/instruments"
        self.timeout = timeout
        self.cache_dir = cache_dir or (Path(__file__).resolve().parents[1] / "cache")
        self.cache_ttl = timedelta(hours=cache_ttl_hours)
        self.local_instruments_csv_path = (
            local_instruments_csv_path or os.getenv("ZERODHA_INSTRUMENTS_CSV_PATH")
        )

    def _auth_headers(self) -> Dict[str, str]:
        """Return the headers needed for authenticated Zerodha REST requests."""
        if not self.api_key or not self.access_token:
            raise ValueError(
                "Zerodha credentials missing. Set ZERODHA_API_KEY and ZERODHA_ACCESS_TOKEN."
            )
        return {
            "Authorization": f"token {self.api_key}:{self.access_token}",
            "X-Kite-Version": "3",
        }

    @staticmethod
    def _cache_filename(exchange: str) -> str:
        """Build a cache filename for the selected exchange master."""
        return f"{exchange.lower()}.cache.json"

    @classmethod
    def _parse_option_symbol(cls, trading_symbol: str) -> Dict[str, Optional[str]]:
        """Extract underlying, strike, and option type from Zerodha symbols."""
        match = cls.OPTION_SYMBOL_PATTERN.match(str(trading_symbol or "").upper())
        if not match:
            return {
                "underlying": None,
                "strike": None,
                "option_type": None,
            }
        return {
            "underlying": match.group("underlying"),
            "strike": match.group("strike"),
            "option_type": match.group("option_type"),
        }

    @staticmethod
    def _normalize_strike(raw_value: Any) -> Optional[float]:
        """Normalize strike values to floats."""
        if raw_value in (None, ""):
            return None
        try:
            return float(raw_value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _normalize_expiry(raw_value: Any) -> Optional[str]:
        """Convert Zerodha expiry values into the common `DDMMMYYYY` format."""
        if raw_value in (None, ""):
            return None
        value = str(raw_value).strip()
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d%b%Y"):
            try:
                return datetime.strptime(value, fmt).strftime("%d%b%Y").upper()
            except ValueError:
                pass
        return None

    @classmethod
    def _normalize_instrument_row(cls, row: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize one instrument-master row into a consistent internal shape."""
        normalized = {str(key).strip().lower(): value for key, value in row.items()}
        trading_symbol = normalized.get("tradingsymbol") or normalized.get("symbol") or ""
        parsed_symbol = cls._parse_option_symbol(trading_symbol)
        return {
            "instrument_token": normalized.get("instrument_token"),
            "exchange_token": normalized.get("exchange_token"),
            "tradingsymbol": trading_symbol,
            "name": str(normalized.get("name") or parsed_symbol.get("underlying") or "").upper(),
            "last_price": normalized.get("last_price"),
            "expiry": cls._normalize_expiry(normalized.get("expiry")),
            "strike": cls._normalize_strike(normalized.get("strike") or parsed_symbol.get("strike")),
            "tick_size": normalized.get("tick_size"),
            "lot_size": normalized.get("lot_size"),
            "instrument_type": str(
                normalized.get("instrument_type") or parsed_symbol.get("option_type") or ""
            ).upper(),
            "segment": str(normalized.get("segment") or "").upper(),
            "exchange": str(normalized.get("exchange") or "").upper(),
        }

    def _parse_instruments_csv(self, csv_text: str) -> List[Dict[str, Any]]:
        """Parse the instruments CSV into normalized rows."""
        rows: List[Dict[str, Any]] = []
        reader = csv.DictReader(csv_text.splitlines())
        for row in reader:
            if not row:
                continue
            normalized_row = self._normalize_instrument_row(row)
            if not normalized_row.get("tradingsymbol"):
                continue
            rows.append(normalized_row)
        return rows

    def get_instrument_master(
        self,
        exchange: str = DEFAULT_EXCHANGE,
        force_refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """Load Zerodha's instrument master from cache, local CSV, or live API."""
        cache_path = self.cache_dir / self._cache_filename(exchange)
        if not force_refresh and cache_path.exists():
            last_modified = datetime.fromtimestamp(cache_path.stat().st_mtime)
            if datetime.now() - last_modified <= self.cache_ttl:
                return json.loads(cache_path.read_text())

        csv_path = self.local_instruments_csv_path
        if csv_path:
            local_path = Path(csv_path).expanduser()
            if not local_path.exists():
                raise ValueError(f"Zerodha local instruments CSV not found: {local_path}")
            csv_text = local_path.read_text()
        else:
            response = requests.get(
                self.instruments_url,
                headers=self._auth_headers(),
                timeout=self.timeout,
            )
            response.raise_for_status()
            csv_text = response.text

        rows = self._parse_instruments_csv(csv_text)
        if exchange:
            rows = [row for row in rows if row.get("exchange") == exchange.upper()]

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(rows))
        return rows

    def get_option_contracts(
        self,
        underlying: str,
        exchange: str = DEFAULT_EXCHANGE,
        expiry: Optional[str] = None,
        force_refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """Filter the instrument master down to CE/PE contracts for one underlying."""
        normalized_underlying = underlying.upper()
        instruments = self.get_instrument_master(exchange=exchange, force_refresh=force_refresh)
        option_contracts: List[Dict[str, Any]] = []

        for instrument in instruments:
            parsed_symbol = self._parse_option_symbol(str(instrument.get("tradingsymbol") or ""))
            name = str(parsed_symbol.get("underlying") or instrument.get("name") or "").upper()
            instrument_type = str(
                instrument.get("instrument_type") or parsed_symbol.get("option_type") or ""
            ).upper()

            if instrument.get("exchange") != exchange.upper():
                continue
            if instrument_type not in {"CE", "PE"}:
                continue
            if name != normalized_underlying:
                continue
            if expiry and instrument.get("expiry") != expiry:
                continue
            option_contracts.append(instrument)

        return option_contracts

    def get_current_or_next_expiry(
        self,
        underlying: str,
        exchange: str = DEFAULT_EXCHANGE,
        as_of: Optional[date] = None,
        force_refresh: bool = False,
    ) -> str:
        """Pick the nearest expiry that is current or upcoming."""
        as_of = as_of or date.today()
        contracts = self.get_option_contracts(
            underlying=underlying,
            exchange=exchange,
            force_refresh=force_refresh,
        )
        if not contracts:
            raise ValueError("No Zerodha option contracts found for the given underlying.")

        expiries = sorted(
            {
                datetime.strptime(expiry, "%d%b%Y").date()
                for expiry in (contract.get("expiry") for contract in contracts)
                if expiry
            }
        )
        current_or_future = [expiry for expiry in expiries if expiry >= as_of]
        if current_or_future:
            return current_or_future[0].strftime("%d%b%Y").upper()

        raise ValueError(
            f"No current or upcoming expiry found on or after {as_of.isoformat()} for the given underlying."
        )

    @classmethod
    def resolve_underlying(cls, symbol: str) -> str:
        """Translate cash index names and common aliases to option-master names."""
        compact = re.sub(r"[^A-Z0-9]", "", symbol.upper())
        aliases = {
            re.sub(r"[^A-Z0-9]", "", quote.split(":", 1)[1]): underlying
            for underlying, quote in cls.UNDERLYING_QUOTE_MAP.items()
        }
        aliases.update({"NIFTY50": "NIFTY", "BANKNIFTY": "BANKNIFTY"})
        return aliases.get(compact, symbol.strip().upper())

    @staticmethod
    def upcoming_expiries(contracts: List[Dict[str, Any]], as_of: date, limit: int = 10) -> List[str]:
        """Return the next listed expiry dates in chronological order."""
        dates = sorted({
            datetime.strptime(str(row["expiry"]), "%d%b%Y").date()
            for row in contracts if row.get("expiry")
        })
        return [value.strftime("%d%b%Y").upper() for value in dates if value >= as_of][:limit]

    def get_quotes(self, instruments: List[str]) -> Dict[str, Dict[str, Any]]:
        """Fetch live quote snapshots for the provided instruments."""
        if not instruments:
            return {}

        response = requests.get(
            f"{self.root_url}/quote",
            headers=self._auth_headers(),
            params=[("i", instrument) for instrument in instruments],
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data", {})
        if not isinstance(data, dict):
            raise ValueError("Zerodha quote response is not a mapping.")
        return data


def _safe_float(value: Any) -> Optional[float]:
    """Convert numeric-looking values to floats while tolerating blanks."""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _empty_zerodha_leg_summary(
    security_id: Optional[str] = None,
    trading_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Return the empty leg shape used before quote enrichment."""
    return {
        "security_id": security_id,
        "trading_symbol": trading_symbol,
        "ltp": None,
        "oi": None,
        "volume": None,
        "bid": None,
        "bid_qty": None,
        "ask": None,
        "ask_qty": None,
        "iv": None,
        "delta": None,
        "theta": None,
        "gamma": None,
        "vega": None,
    }


def _zerodha_underlying_query(underlying: str) -> Optional[str]:
    """Map logical underlying names to Zerodha quote symbols."""
    return ZerodhaOptionChainClient.UNDERLYING_QUOTE_MAP.get(underlying.upper())


def _apply_zerodha_quote_to_leg(leg: Dict[str, Any], quote: Dict[str, Any]) -> None:
    """Copy Zerodha quote fields into the unified CE/PE leg structure."""
    depth = quote.get("depth", {})
    buy_depth = depth.get("buy", []) if isinstance(depth, dict) else []
    sell_depth = depth.get("sell", []) if isinstance(depth, dict) else []
    best_bid = buy_depth[0] if buy_depth else {}
    best_ask = sell_depth[0] if sell_depth else {}

    ohlc = quote.get("ohlc", {}) if isinstance(quote.get("ohlc"), dict) else {}
    leg["ltp"] = _safe_float(quote.get("last_price"))
    leg["oi"] = _safe_float(quote.get("oi"))
    leg["volume"] = _safe_float(quote.get("volume")) or _safe_float(quote.get("last_quantity"))
    leg["bid"] = _safe_float(best_bid.get("price"))
    leg["bid_qty"] = _safe_float(best_bid.get("quantity"))
    leg["ask"] = _safe_float(best_ask.get("price"))
    leg["ask_qty"] = _safe_float(best_ask.get("quantity"))
    if leg["ltp"] is None:
        leg["ltp"] = _safe_float(ohlc.get("close"))


def simplify_zerodha_option_chain(
    contracts: List[Dict[str, Any]],
    expiry: str,
    underlying: Optional[str] = None,
    client: Optional[ZerodhaOptionChainClient] = None,
    strikes_around_spot: int = 5,
) -> Dict[str, Any]:
    """Build the final unified option chain and calculate missing Greeks locally."""
    if not contracts:
        return {
            "broker": "zerodha",
            "expiry": expiry,
            "underlying_ltp": None,
            "ltp_status": "unavailable",
            "ltp_error": None,
            "nearest_strike": None,
            "strike_count": 0,
            "shown_strikes": 0,
            "strikes": {},
        }

    strike_map: Dict[float, Dict[str, Any]] = {}
    for contract in contracts:
        parsed_symbol = ZerodhaOptionChainClient._parse_option_symbol(
            str(contract.get("tradingsymbol") or "")
        )
        strike = ZerodhaOptionChainClient._normalize_strike(
            contract.get("strike") or parsed_symbol.get("strike")
        )
        option_type = str(
            contract.get("instrument_type") or parsed_symbol.get("option_type") or ""
        ).upper()
        if strike is None or option_type not in {"CE", "PE"}:
            continue

        strike_entry = strike_map.setdefault(
            strike,
            {
                "ce": _empty_zerodha_leg_summary(),
                "pe": _empty_zerodha_leg_summary(),
            },
        )
        strike_entry[option_type.lower()] = _empty_zerodha_leg_summary(
            security_id=(
                f"{contract.get('exchange')}:{contract.get('tradingsymbol')}"
                if contract.get("exchange") and contract.get("tradingsymbol")
                else None
            ),
            trading_symbol=contract.get("tradingsymbol"),
        )

    sorted_strikes = sorted(strike_map.keys())
    if not sorted_strikes:
        return {
            "broker": "zerodha",
            "expiry": expiry,
            "underlying_ltp": None,
            "ltp_status": "unavailable",
            "ltp_error": None,
            "nearest_strike": None,
            "strike_count": 0,
            "shown_strikes": 0,
            "strikes": {},
        }

    underlying_ltp: Optional[float] = None
    ltp_error: Optional[str] = None
    quote_map: Dict[str, Dict[str, Any]] = {}

    if client:
        try:
            quote_queries: List[str] = []
            if underlying:
                underlying_query = _zerodha_underlying_query(underlying)
                if underlying_query:
                    quote_queries.append(underlying_query)

            for strike_entry in strike_map.values():
                for leg_key in ("ce", "pe"):
                    security_id = strike_entry[leg_key].get("security_id")
                    if security_id:
                        quote_queries.append(str(security_id))

            quote_queries = list(dict.fromkeys(quote_queries))
            quote_map = client.get_quotes(quote_queries)

            if underlying:
                underlying_query = _zerodha_underlying_query(underlying)
                if underlying_query:
                    underlying_quote = quote_map.get(underlying_query)
                    if underlying_quote:
                        underlying_ltp = _safe_float(underlying_quote.get("last_price"))
        except Exception as exc:
            ltp_error = str(exc)

    if underlying_ltp is None:
        center_index = len(sorted_strikes) // 2
    else:
        center_index = bisect_left(sorted_strikes, float(underlying_ltp))
        if center_index >= len(sorted_strikes):
            center_index = len(sorted_strikes) - 1
        elif center_index > 0:
            previous_strike = sorted_strikes[center_index - 1]
            current_strike = sorted_strikes[center_index]
            if abs(previous_strike - float(underlying_ltp)) <= abs(current_strike - float(underlying_ltp)):
                center_index -= 1

    start_index = max(0, center_index - strikes_around_spot)
    end_index = min(len(sorted_strikes), center_index + strikes_around_spot + 1)

    selected_strikes: Dict[str, Any] = {}
    for strike in sorted_strikes[start_index:end_index]:
        label = str(int(strike)) if strike.is_integer() else str(strike)
        strike_entry = strike_map[strike]
        for leg_key in ("ce", "pe"):
            leg = strike_entry[leg_key]
            security_id = leg.get("security_id")
            if not security_id:
                continue
            quote = quote_map.get(str(security_id))
            if quote:
                _apply_zerodha_quote_to_leg(leg, quote)
            enrich_leg_with_calculated_greeks(
                leg,
                underlying_ltp=underlying_ltp,
                strike=strike,
                expiry=expiry,
                option_type=leg_key.upper(),
            )
        selected_strikes[label] = strike_entry

    backfill_missing_greeks(
        selected_strikes,
        underlying_ltp=underlying_ltp,
        expiry=expiry,
    )

    return {
        "broker": "zerodha",
        "expiry": expiry,
        "underlying_ltp": underlying_ltp,
        "ltp_status": "available" if quote_map else "unavailable",
        "ltp_error": ltp_error,
        "nearest_strike": sorted_strikes[center_index],
        "strike_count": len(strike_map),
        "shown_strikes": len(selected_strikes),
        "strikes": selected_strikes,
    }


def fetch_normalized_zerodha_option_chain(
    underlying: str,
    expiry: str,
    exchange: str = ZerodhaOptionChainClient.DEFAULT_EXCHANGE,
    force_refresh: bool = False,
    strikes_around_spot: int = 5,
) -> Dict[str, Any]:
    """Fetch an exact-expiry Zerodha chain and normalize it."""
    client = ZerodhaOptionChainClient()
    contracts = client.get_option_contracts(
        underlying=underlying,
        exchange=exchange,
        expiry=expiry,
        force_refresh=force_refresh,
    )
    return simplify_zerodha_option_chain(
        contracts=contracts,
        expiry=expiry,
        underlying=underlying,
        client=client,
        strikes_around_spot=strikes_around_spot,
    )


def fetch_zerodha_option_chain_for_nearest_expiry(
    underlying: str,
    exchange: str = ZerodhaOptionChainClient.DEFAULT_EXCHANGE,
    force_refresh: bool = False,
    strikes_around_spot: int = 5,
) -> Dict[str, Any]:
    """Auto-pick expiry first, then return a normalized Zerodha chain."""
    client = ZerodhaOptionChainClient()
    expiry = client.get_current_or_next_expiry(
        underlying=underlying,
        exchange=exchange,
        force_refresh=force_refresh,
    )
    contracts = client.get_option_contracts(
        underlying=underlying,
        exchange=exchange,
        expiry=expiry,
        force_refresh=force_refresh,
    )
    return simplify_zerodha_option_chain(
        contracts=contracts,
        expiry=expiry,
        underlying=underlying,
        client=client,
        strikes_around_spot=strikes_around_spot,
    )


if __name__ == "__main__":
    underlying = os.getenv("ZERODHA_UNDERLYING", "NIFTY").strip() or "NIFTY"
    exchange = (
        os.getenv("ZERODHA_EXCHANGE") or ""
    ).strip() or ("BFO" if underlying.upper() in {"SENSEX", "BANKEX"} else "NFO")
    exact_expiry = (os.getenv("ZERODHA_EXPIRY") or "").strip().upper()
    force_refresh = (os.getenv("ZERODHA_FORCE_REFRESH") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
    }
    client = ZerodhaOptionChainClient()

    try:
        expiry = exact_expiry or client.get_current_or_next_expiry(
            underlying=underlying,
            exchange=exchange,
            force_refresh=force_refresh,
        )
        if exact_expiry:
            print(f"Selected expiry from env: {expiry}")
        else:
            print(f"Selected current/upcoming expiry on or after today: {expiry}")

        contracts = client.get_option_contracts(
            underlying=underlying,
            exchange=exchange,
            expiry=expiry,
            force_refresh=force_refresh,
        )
        print("Option chain constructed successfully from Zerodha instruments.")
        pprint(
            simplify_zerodha_option_chain(
                contracts=contracts,
                expiry=expiry,
                underlying=underlying,
                client=client,
            )
        )
    except Exception as exc:
        print(f"Error: {exc}")
