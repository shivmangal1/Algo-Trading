# server/orderengine/kotak_orders.py
from __future__ import annotations
from typing import Any, Dict, Optional, List
import json
import os
import csv
import base64
import binascii
import hashlib
import hmac
import struct
import time
from functools import lru_cache
from types import SimpleNamespace

import requests
from flask import current_app, has_app_context

try:
    from models import BrokerAuthState, db, BrokerOrder
except ImportError:
    BrokerAuthState = Any
    BrokerOrder = None
    db = None

try:
    from networking import build_user_requests_session, get_assigned_outbound_ip
except ImportError:
    def build_user_requests_session(user_id: int, broker: str = "kotak"):
        return requests.Session()

    def get_assigned_outbound_ip(user_id: int, broker: str = "kotak"):
        return None


# -----------------------------------------------------------------------------
# Helpers to read auth + build headers
# -----------------------------------------------------------------------------
def _get_kotak_auth_state(user_id: int) -> BrokerAuthState:
    st: Optional[BrokerAuthState] = None
    if BrokerOrder is not None:
        st = BrokerAuthState.query.filter_by(user_id=user_id, broker="kotak").first()

    if st is None:
        st = SimpleNamespace(
            final_token=(os.getenv("KOTAK_FINAL_TOKEN") or "").strip(),
            sid=(os.getenv("KOTAK_SID") or "").strip(),
            rid=(os.getenv("KOTAK_BASE_URL") or "https://mis.kotaksecurities.com").strip(),
        )

    if not st or not st.final_token or not st.sid:
        raise RuntimeError("Kotak auth/session not initialized for this user")

    return st


def _get_kotak_auth_headers(st: BrokerAuthState) -> Dict[str, str]:
    """
    Build the exact same headers as your working test script.
    """
    return {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _totp_now(secret: str, period: int = 30, digits: int = 6) -> str:
    normalized = (secret or "").strip().replace(" ", "").upper()
    try:
        key = base64.b32decode(normalized + "=" * ((8 - len(normalized) % 8) % 8), casefold=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError("Kotak TOTP secret is invalid") from exc
    counter = int(time.time()) // period
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def _refresh_kotak_session(st: BrokerAuthState, http_client: Any) -> bool:
    """Refresh an expired trading session from the strategy's saved environment."""
    consumer_key = (os.getenv("KOTAK_CONSUMER_KEY") or "").strip()
    mobile = (os.getenv("KOTAK_MOBILE_NUMBER") or "").strip()
    ucc = (os.getenv("KOTAK_UCC") or "").strip()
    mpin = (os.getenv("KOTAK_MPIN") or "").strip()
    totp_secret = (os.getenv("KOTAK_TOTP_SECRET") or "").strip()
    login_base = (os.getenv("KOTAK_LOGIN_BASE_URL") or os.getenv("KOTAK_BASE_URL") or st.rid or "").strip().rstrip("/")
    if not all((consumer_key, mobile, ucc, mpin, totp_secret, login_base)):
        return False
    common_headers = {
        "Authorization": consumer_key,
        "neo-fin-key": "neotradeapi",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    login = http_client.post(
        f"{login_base}/login/1.0/tradeApiLogin", headers=common_headers,
        json={"mobileNumber": mobile, "ucc": ucc, "totp": _totp_now(totp_secret)}, timeout=30,
    )
    try:
        login_body = login.json()
    except Exception:
        return False
    login_data = login_body.get("data") if isinstance(login_body, dict) else None
    login_data = login_data if isinstance(login_data, dict) else {}
    view_token = login_data.get("token") or login_body.get("token")
    sid = login_data.get("sid") or login_body.get("sid")
    if login.status_code not in (200, 201) or not view_token or not sid:
        return False
    validation = http_client.post(
        f"{login_base}/login/1.0/tradeApiValidate",
        headers={**common_headers, "sid": str(sid), "Auth": str(view_token)},
        json={"mpin": mpin}, timeout=30,
    )
    try:
        validation_body = validation.json()
    except Exception:
        return False
    validation_data = validation_body.get("data") if isinstance(validation_body, dict) else None
    validation_data = validation_data if isinstance(validation_data, dict) else {}
    final_token = validation_data.get("token") or validation_body.get("token")
    if validation.status_code not in (200, 201) or not final_token:
        return False
    st.final_token = str(final_token)
    st.sid = str(validation_data.get("sid") or validation_body.get("sid") or sid)
    st.rid = str(validation_data.get("baseUrl") or validation_body.get("baseUrl") or login_base)
    os.environ.update(KOTAK_FINAL_TOKEN=st.final_token, KOTAK_SID=st.sid, KOTAK_BASE_URL=st.rid)
    return True


def _get_base_url(st: BrokerAuthState) -> str:
    """
    Resolve base URL from BrokerAuthState.rid, app config, or default MIS host.
    """
    base_url = (st.rid or "").strip().rstrip("/")
    if not base_url:
        try:
            base_url = (current_app.config.get("KOTAK_BASE_URL") or "").strip().rstrip("/")
        except RuntimeError:
            pass
    if not base_url:
        base_url = "https://mis.kotaksecurities.com"
    return base_url


# -----------------------------------------------------------------------------
# NEW: CSV lookup for Kotak ts using instrument_key (NSE_FO|65621)
# -----------------------------------------------------------------------------
_SERVER_DIR = os.path.dirname(os.path.dirname(__file__))
_PROJECT_DIR = os.path.dirname(_SERVER_DIR)
_COMPLETE_CSV_PATHS = (
    os.path.join(_SERVER_DIR, "complete.csv"),
    os.path.join(_PROJECT_DIR, "complete.csv"),
)


@lru_cache(maxsize=1)
def _load_complete_csv_rows() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for path in _COMPLETE_CSV_PATHS:
        if not os.path.exists(path):
            continue
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for r in reader:
                key = str(r.get("instrument_key") or r.get("exchange_token") or "")
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                rows.append(r)
    return rows


def _lookup_ts_from_complete_csv(instrument_key: str) -> Optional[str]:
    """
    Use complete.csv as source-of-truth.
    instrument_key: "NSE_FO|65621"
    match columns:
      - instrument_key == given (best)
      - else exchange + exchange_token == token
    returns: tradingsymbol (e.g. "NIFTY25DEC26050CE")
    """
    if not instrument_key or "|" not in instrument_key:
        return None

    exch, token = instrument_key.split("|", 1)
    exch = exch.upper()
    token = str(token)

    rows = _load_complete_csv_rows()

    # 1) best: direct instrument_key match
    for r in rows:
        if (r.get("instrument_key") or "") == instrument_key and r.get("tradingsymbol"):
            return str(r["tradingsymbol"])

    # 2) fallback: exchange + exchange_token match
    for r in rows:
        if (r.get("exchange") or "").upper() == exch and str(r.get("exchange_token") or "") == token:
            ts = r.get("tradingsymbol")
            if ts:
                return str(ts)

    return None


# -----------------------------------------------------------------------------
# Trading symbol formatter (fallback only)
#   Upstox-style: "NIFTY 26200 CE 02 DEC 25"
#   Kotak-style : "NIFTY25D0226200CE"
# -----------------------------------------------------------------------------
def _infer_kotak_ts_from_symbol(symbol: str) -> str:
    if not symbol:
        return symbol

    try:
        norm = symbol.replace("-", " ")
        parts = norm.split()

        # Expected: [UNDERLYING, STRIKE, CE/PE, DD, MON, YYYY/YY]
        # Example : ['NIFTY', '26200', 'CE', '02', 'DEC', '25']
        if len(parts) < 6:
            raise ValueError("Unexpected symbol format")

        underlying = parts[0].upper()
        strike = parts[1].replace(",", "")
        opt_type = parts[2].upper()
        day = parts[3].zfill(2)
        mon = parts[4][:3].upper()
        year = parts[5]

        # last 2 digits of year
        if len(year) == 4:
            year = year[-2:]

        # Kotak/NSEFO monthly code: 1-9 for Jan-Sep, O/N/D for Oct-Dec.
        mon_code_map = {
            "JAN": "1",
            "FEB": "2",
            "MAR": "3",
            "APR": "4",
            "MAY": "5",
            "JUN": "6",
            "JUL": "7",
            "AUG": "8",
            "SEP": "9",
            "OCT": "O",
            "NOV": "N",
            "DEC": "D",
        }
        mon_code = mon_code_map.get(mon, "D")

        # Final trading symbol
        ts = f"{underlying}{year}{mon_code}{day}{strike}{opt_type}"
        return ts
    except Exception:
        return symbol


# -----------------------------------------------------------------------------
# Fetch single order row from ORDER BOOK
# -----------------------------------------------------------------------------
def _fetch_kotak_order_from_order_book(
    st: BrokerAuthState,
    n_ord_no: str,
    http_client=requests,
) -> Optional[Dict[str, Any]]:
    """
    Call Kotak Order Book:
      <baseUrl>/quick/user/orders
    and return the single row that matches nOrdNo (if any).
    """
    if not n_ord_no:
        return None

    base_url = _get_base_url(st)
    url = f"{base_url}/quick/user/orders"
    headers = _get_kotak_auth_headers(st)

    resp = http_client.get(url, headers=headers, timeout=10)

    try:
        data = resp.json()
    except Exception:
        raise RuntimeError(f"Kotak order book failed ({resp.status_code}): {resp.text}")

    if resp.status_code != 200 or str(data.get("stat")).lower() != "ok":
        raise RuntimeError(f"Kotak order book failed ({resp.status_code}): {data}")

    rows = data.get("data") or []
    n_str = str(n_ord_no)

    for row in rows:
        if str(row.get("nOrdNo")) == n_str:
            return row

    return None


# -----------------------------------------------------------------------------
# Status normalization (so MTM sees filled orders)
# -----------------------------------------------------------------------------
def _norm_kotak_status(raw_status: Optional[str]) -> str:
    s = (raw_status or "").strip().upper()
    if s in ("COMPLETE", "COMPLETED", "TRADED", "EXECUTED", "FILLED", "SUCCESS"):
        return "FILLED"
    if s in ("REJECTED", "RJECT", "RJCT"):
        return "REJECTED"
    if s in ("CANCELLED", "CANCELED", "CANCELED", "CNCL"):
        return "CANCELLED"
    if not s:
        return "UNKNOWN"
    return s


def _safe_int(x: Any) -> Optional[int]:
    try:
        if x is None or x == "":
            return None
        return int(float(x))
    except Exception:
        return None


def _safe_float(x: Any) -> Optional[float]:
    try:
        if x is None or x == "":
            return None
        return float(x)
    except Exception:
        return None


def _market_protection_percent(order_type: str, extra_fields: Dict[str, Any]) -> str:
    """Return Kotak's native MPP percentage for market orders."""
    if order_type != "MKT":
        return "0"
    raw_value = extra_fields.get("mp")
    if raw_value in (None, ""):
        raw_value = os.getenv("KOTAK_MARKET_PROTECTION_PERCENT", "5")
    try:
        value = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Kotak market protection must be a number from 0 to 20 percent") from exc
    if not 0 <= value <= 20:
        raise ValueError("Kotak market protection must be between 0 and 20 percent")
    return f"{value:g}"


# -----------------------------------------------------------------------------
# Upsert Order Book row into BrokerOrder (NO duplicates)
# -----------------------------------------------------------------------------
def _save_kotak_order_book_row_to_db(
    user_id: int,
    instrument_key: str,
    row: Dict[str, Any],
    trade_mode: Optional[str] = None,
    strategy_name: Optional[str] = None,
):
    """
    Upsert a single Order Book row into BrokerOrder.
    Ensures MTM can read filled_qty + avg_price + status properly.
    """
    if not row:
        return

    trade_mode_norm = (trade_mode or "").upper() or None
    order_id = str(row.get("nOrdNo") or "")

    if not order_id:
        return

    try:
        # ✅ Upsert by (user_id, broker, order_id)
        rec = (
            BrokerOrder.query.filter_by(user_id=user_id, broker="kotak", order_id=order_id)
            .order_by(BrokerOrder.id.desc())
            .first()
        )
        if not rec:
            rec = BrokerOrder()
            if hasattr(rec, "user_id"):
                rec.user_id = user_id
            if hasattr(rec, "broker"):
                rec.broker = "kotak"
            if hasattr(rec, "order_id"):
                rec.order_id = order_id
            db.session.add(rec)

        # quantities/prices
        qty = _safe_int(row.get("qty"))
        fl = _safe_int(row.get("flQty") or row.get("fldQty"))
        avg = _safe_float(row.get("avgPrc"))
        prc = _safe_float(row.get("prc"))

        # status normalize (critical for MTM)
        status = _norm_kotak_status(row.get("ordSt") or row.get("stat"))

        # trading symbol from book row if available
        trd_sym = row.get("trdSym") or row.get("sym") or row.get("tsym")

        mapping = {
            "exchange_order_id": row.get("exOrdId") or row.get("exchOrdId"),
            "instrument_key": instrument_key,
            "trading_symbol": trd_sym,
            "transaction_type": row.get("trnsTp"),
            "product": row.get("prod"),
            "order_type": row.get("prcTp"),
            "quantity": qty,
            "filled_quantity": fl,
            "pending_quantity": _safe_int(row.get("pdQty")) if "pdQty" in row else None,
            "price": prc,
            "average_price": avg,
            "status": status,
            "rej_reason": row.get("rejRsn"),
            "trade_mode": trade_mode_norm,
            "strategy_name": strategy_name,
            "raw_json": json.dumps(row),
        }

        for attr, value in mapping.items():
            if value is not None and hasattr(rec, attr):
                setattr(rec, attr, value)

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        if has_app_context():
            current_app.logger.exception(
                "[kotak_orders] Failed upserting BrokerOrder from order book: %s",
                e,
            )


def _is_final_row(row: Dict[str, Any]) -> bool:
    """
    Decide if Kotak order is final enough for MTM:
      status FILLED + filled qty > 0 + avg price > 0
    """
    if not row:
        return False
    status = _norm_kotak_status(row.get("ordSt") or row.get("stat"))
    fl = _safe_int(row.get("flQty") or row.get("fldQty"))
    avg = _safe_float(row.get("avgPrc"))
    return status == "FILLED" and (fl or 0) > 0 and (avg or 0.0) > 0.0


def _poll_order_book_until_final(
    st: BrokerAuthState,
    user_id: int,
    instrument_key: str,
    n_ord_no: str,
    trade_mode_norm: str,
    strategy_name: Optional[str],
    http_client=requests,
    max_wait_sec: int = 12,
    sleep_sec: float = 1.0,
) -> Dict[str, Any]:
    """
    Poll order book for a few seconds until row becomes final (FILLED).
    Saves/upserts each time so DB gets updated ASAP.
    """
    started = time.time()
    last_row: Optional[Dict[str, Any]] = None

    while True:
        try:
            row = _fetch_kotak_order_from_order_book(st, n_ord_no, http_client=http_client)
            if row:
                last_row = row
                _save_kotak_order_book_row_to_db(
                    user_id=user_id,
                    instrument_key=instrument_key,
                    row=row,
                    trade_mode=trade_mode_norm,
                    strategy_name=strategy_name,
                )
                if _is_final_row(row):
                    return {"ok": True, "reason": "finalized", "row": row}
        except Exception as e:
            if has_app_context():
                current_app.logger.warning(
                    "[kotak_orders] poll error for nOrdNo=%s: %s", n_ord_no, e
                )

        if time.time() - started >= max_wait_sec:
            return {"ok": False, "reason": "db_poll_timeout", "row": last_row}

        time.sleep(sleep_sec)


# -----------------------------------------------------------------------------
# (Optional) Order history helpers – kept for future use, not used currently
# -----------------------------------------------------------------------------
def _fetch_kotak_order_history(
    st: BrokerAuthState,
    n_ord_no: str,
    http_client=requests,
) -> List[Dict[str, Any]]:
    """
    Call Kotak user order history:
      <baseUrl>/quick/user/order/history
    with jData={"nOrdNo": "<nOrdNo>"} and return data list.
    NOTE: This endpoint is 404 on your env; we don't rely on it now.
    """
    if not n_ord_no:
        return []

    base_url = _get_base_url(st)
    url = f"{base_url}/quick/user/order/history"
    headers = _get_kotak_auth_headers(st)

    params = {
        "jData": json.dumps({"nOrdNo": str(n_ord_no)}, separators=(",", ":"))
    }

    resp = http_client.get(url, headers=headers, params=params, timeout=10)

    try:
        data = resp.json()
    except Exception:
        raise RuntimeError(f"Kotak order history failed ({resp.status_code}): {resp.text}")

    if resp.status_code != 200 or str(data.get("stat")).lower() != "ok":
        raise RuntimeError(f"Kotak order history failed ({resp.status_code}): {data}")

    return data.get("data") or []


def _save_kotak_order_history_to_db(
    user_id: int,
    instrument_key: str,
    history: List[Dict[str, Any]],
    trade_mode: Optional[str] = None,
):
    """
    Save the *latest* history event into BrokerOrder.
    Not used right now, but kept for reference.
    """
    if not history:
        return

    latest = history[-1]
    trade_mode_norm = (trade_mode or "").upper() or None

    try:
        rec = BrokerOrder()
        mapping = {
            "user_id": user_id,
            "broker": "kotak",
            "order_id": latest.get("nOrdNo"),
            "exchange_order_id": latest.get("exOrdId") or latest.get("exchOrdId"),
            "instrument_key": instrument_key,
            "trading_symbol": latest.get("trdSym") or latest.get("sym") or latest.get("tsym"),
            "transaction_type": latest.get("trnsTp"),
            "product": latest.get("prod"),
            "order_type": latest.get("prcTp"),
            "quantity": latest.get("qty"),
            "filled_quantity": latest.get("flQty") or latest.get("qty"),
            "pending_quantity": latest.get("pdQty") if "pdQty" in latest else None,
            "price": latest.get("prc"),
            "average_price": latest.get("avgPrc"),
            "status": latest.get("ordSt"),
            "rej_reason": latest.get("rejRsn"),
            "trade_mode": trade_mode_norm,
            "raw_json": json.dumps(history),
        }

        for attr, value in mapping.items():
            if value is not None and hasattr(rec, attr):
                setattr(rec, attr, value)

        db.session.add(rec)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        if has_app_context():
            current_app.logger.exception(
                "[kotak_orders] Failed saving BrokerOrder from history: %s",
                e,
            )


# -----------------------------------------------------------------------------
# Main entry used by orderengine.place_order(...)
# -----------------------------------------------------------------------------
def place_kotak_order_for_user(
    user_id: int,
    instrument_key: str,
    side: str,
    qty: int,
    product: str,
    order_type: str,
    validity: str,
    price: float | None = None,
    trigger_price: float | None = None,
    symbol: str | None = None,
    amo: bool = False,
    extra_fields: Dict[str, Any] | None = None,
    trade_mode: Optional[str] = None,
    strategy_name: Optional[str] = None,
    auth_state: Any = None,
    http_client: Any = None,
) -> Dict[str, Any]:
    """
    Place an order on Kotak using the 'quick/order/rule/ms/place' API.

    After successful place:
      - poll Order Book for a few seconds
      - upsert into BrokerOrder (so MTM sees filled order)
    """
    if extra_fields is None:
        extra_fields = {}

    # normalise mode: prefer explicit arg, else extra_fields["mode"], default LIVE
    trade_mode_norm = ((trade_mode or extra_fields.get("mode") or "LIVE").upper())

    # ------------------------------------------------------------------
    # 1) instrument_key → exchange segment
    # ------------------------------------------------------------------
    try:
        exch, tok = instrument_key.split("|", 1)
    except ValueError:
        raise RuntimeError(f"Invalid instrument_key for Kotak: {instrument_key!r}")

    exch = exch.upper()

    # map to Kotak 'es'
    if exch in ("NSE_EQ", "NSE_CM"):
        es = "nse_cm"
    elif exch in ("BSE_EQ", "BSE_CM"):
        es = "bse_cm"
    elif exch in ("NSE_FO", "NSE_FNO"):
        es = "nse_fo"
    elif exch in ("BSE_FO", "BSE_FNO"):
        es = "bse_fo"
    elif exch in ("MCX_FO", "MCX"):
        es = "mcx_fo"
    else:
        es = extra_fields.get("es", exch.lower())

    # ------------------------------------------------------------------
    # 2) product → pc
    # ------------------------------------------------------------------
    prod = (product or "").upper()
    if es in ("nse_fo", "bse_fo", "mcx_fo"):
        pc = extra_fields.get("pc") or "NRML"
    else:
        if prod in ("DELIVERY", "CNC"):
            pc = "CNC"
        elif prod in ("INTRADAY", "MIS"):
            pc = "MIS"
        elif prod in ("NRML", "NORMAL"):
            pc = "NRML"
        elif prod == "MTF":
            pc = "MTF"
        else:
            pc = extra_fields.get("pc") or "MIS"

    # ------------------------------------------------------------------
    # 3) order_type → pt
    # ------------------------------------------------------------------
    ot = (order_type or "").upper()
    if ot in ("MARKET", "MKT"):
        pt = "MKT"
    elif ot in ("LIMIT", "LMT", "L"):
        pt = "L"
    elif ot in ("SL", "STOPLOSS"):
        pt = "SL"
    elif ot in ("SL-M", "SLM", "STOPLOSS_MARKET"):
        pt = "SL-M"
    else:
        pt = extra_fields.get("pt", "MKT")

    # ------------------------------------------------------------------
    # 4) side → tt
    # ------------------------------------------------------------------
    s = (side or "").upper()
    tt = extra_fields.get("tt") or ("B" if s == "BUY" else "S")

    # ------------------------------------------------------------------
    # 5) price (pr) / trigger (tp)
    # ------------------------------------------------------------------
    if pt == "MKT":
        pr = "0"
    else:
        if price is None:
            pr = extra_fields.get("pr", "0")
        else:
            pr = f"{float(price):.2f}"

    tp = "0" if trigger_price is None else f"{float(trigger_price):.2f}"

    # ------------------------------------------------------------------
    # 6) quantity
    # ------------------------------------------------------------------
    qt = str(int(qty))

    # ------------------------------------------------------------------
    # 7) AMO flag
    # ------------------------------------------------------------------
    am = "YES" if amo else "NO"

    # ------------------------------------------------------------------
    # 8) trading symbol (ts)
    # ------------------------------------------------------------------
    # PRIORITY (BEST):
    #   0) complete.csv using instrument_key  ✅ (NEW)
    #   1) extra_fields["ts"]
    #   2) extra_fields["kotak_ts"]
    #   3) infer from Upstox-style symbol
    ts = _lookup_ts_from_complete_csv(instrument_key)

    if not ts:
        ts = (
            str(extra_fields.get("ts"))
            if extra_fields.get("ts") not in (None, "")
            else (
                str(extra_fields.get("kotak_ts"))
                if extra_fields.get("kotak_ts") not in (None, "")
                else _infer_kotak_ts_from_symbol(symbol or "")
            )
        )

    if not ts:
        # last fallback – in worst case use token
        ts = tok

    # ------------------------------------------------------------------
    # 9) jData (same structure as your working script)
    # ------------------------------------------------------------------
    jdata: Dict[str, Any] = {
        "am": am,
        "dq": str(extra_fields.get("dq", "0")),
        "es": es,
        "mp": _market_protection_percent(pt, extra_fields),
        "pc": pc,
        "pf": str(extra_fields.get("pf", "N")),
        "pr": pr,
        "pt": pt,
        "qt": qt,
        "rt": (validity or "DAY").upper(),
        "tp": tp,
        "ts": ts,
        "tt": tt,
    }

    # allow overrides from extra_fields
    for key in ("am", "dq", "es", "pc", "pf", "pr", "pt", "qt", "rt", "tp", "ts", "tt"):
        if key in extra_fields and extra_fields[key] is not None:
            jdata[key] = str(extra_fields[key])

    # ------------------------------------------------------------------
    # 10) Build URL + headers from BrokerAuthState
    # ------------------------------------------------------------------
    st = auth_state or _get_kotak_auth_state(user_id)
    assigned_outbound_ip = get_assigned_outbound_ip(user_id, broker="kotak")
    http_client = http_client or build_user_requests_session(user_id, broker="kotak")
    base_url = _get_base_url(st)
    url = f"{base_url}/quick/order/rule/ms/place"
    headers = _get_kotak_auth_headers(st)

    form_body = {
        "jData": json.dumps(jdata, separators=(",", ":")),
    }

    if has_app_context() and current_app.debug:
        current_app.logger.info(
            "[kotak_orders] POST %s jData=%s trade_mode=%s",
            url,
            form_body["jData"],
            trade_mode_norm,
        )

    # ------------------------------------------------------------------
    # 11) Call Kotak API (place order)
    # ------------------------------------------------------------------
    resp = http_client.post(url, headers=headers, data=form_body, timeout=10)
    if resp.status_code == 401 and _refresh_kotak_session(st, http_client):
        url = f"{_get_base_url(st)}/quick/order/rule/ms/place"
        resp = http_client.post(
            url, headers=_get_kotak_auth_headers(st), data=form_body, timeout=10
        )

    try:
        data = resp.json()
    except Exception:
        return {
            "ok": False,
            "broker": "kotak",
            "http_status": resp.status_code,
            "error": f"Kotak order failed ({resp.status_code}): non-JSON response",
            "raw": {"text": (resp.text or "")[:500]},
            "trade_mode": trade_mode_norm,
            "finalize": {"ok": False, "reason": "non_json_response", "row": None},
        }

    if resp.status_code != 200 or str(data.get("stat")).lower() != "ok":
        err_msg = data.get("errMsg") or data.get("message") or str(data)
        http_code = resp.status_code
        reason = "kotak_token_expired" if http_code == 401 else f"kotak_api_error_{http_code}"
        if has_app_context():
            current_app.logger.error(
                "[kotak_orders] Order placement failed http=%s reason=%s err=%s jData=%s",
                http_code, reason, err_msg, jdata,
            )
        return {
            "ok": False,
            "broker": "kotak",
            "http_status": http_code,
            "error": f"Kotak API {http_code}: {err_msg}",
            "reason": reason,
            "raw": data,
            "trade_mode": trade_mode_norm,
            "finalize": {"ok": False, "reason": reason, "row": None},
        }

    n_ord_no = data.get("nOrdNo")
    history: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 12) Poll ORDER BOOK row & upsert to DB (so MTM sees filled order)
    # ------------------------------------------------------------------
    finalize = {"ok": False, "reason": "no_nOrdNo", "row": None}
    try:
        if n_ord_no and db is not None and BrokerOrder is not None:
            finalize = _poll_order_book_until_final(
                st=st,
                user_id=user_id,
                instrument_key=instrument_key,
                n_ord_no=str(n_ord_no),
                trade_mode_norm=trade_mode_norm,
                strategy_name=strategy_name,
                http_client=http_client,
                max_wait_sec=int(extra_fields.get("finalize_wait_sec", 12)),
                sleep_sec=float(extra_fields.get("finalize_sleep_sec", 1.0)),
            )
        elif not n_ord_no:
            if has_app_context():
                current_app.logger.warning("[kotak_orders] place ok but missing nOrdNo")
        else:
            finalize = {
                "ok": True,
                "reason": "standalone_order_accepted",
                "row": None,
            }
    except Exception as e:
        if has_app_context():
            current_app.logger.exception(
                "[kotak_orders] Failed finalize poll for %s: %s",
                n_ord_no,
                e,
            )
        finalize = {"ok": False, "reason": "finalize_exception", "error": str(e), "row": None}

    # ------------------------------------------------------------------
    # 13) Final response back to engine
    # ------------------------------------------------------------------
    return {
        "ok": True,
        "broker": "kotak",
        "assigned_outbound_ip": assigned_outbound_ip,
        "order_id": str(n_ord_no) if n_ord_no is not None else None,
        "nOrdNo": n_ord_no,
        "raw": data,
        "jData": jdata,
        "history": history,         # kept for interface compatibility
        "trade_mode": trade_mode_norm,
        "finalize": finalize,       # NEW but non-breaking (extra info only)
    }
