# server/broker/kotak.py
from __future__ import annotations

import os
import base64
import json as pyjson
from datetime import datetime, timedelta

import requests
from flask import Blueprint, jsonify, request, session

from models import (
    db,
    get_broker_credentials,
    get_or_create_auth_state,
    BrokerAuthState,
)

try:
    from networking import build_user_requests_session
except Exception:
    from server.networking import build_user_requests_session


from urllib.parse import quote as urlquote
kotak_bp = Blueprint("kotak_bp", __name__)

# Hosts (override via env if needed)
KOTAK_NAPI = os.getenv("KOTAK_NAPI", "https://napi.kotaksecurities.com")
KOTAK_GW   = os.getenv("KOTAK_BASE", "https://gw-napi.kotaksecurities.com")
KOTAK_MIS = os.getenv("KOTAK_MIS", "https://mis.kotaksecurities.com")

def _get_saved_access_token(uid: int) -> str | None:
    creds = get_broker_credentials(uid, "kotak")
    tok = (creds or {}).get("token")
    return tok.strip() if isinstance(tok, str) else None


# ---------- helpers ----------
def _require_user():
    uid = session.get("user_id")
    if not uid:
        return None, (jsonify({"error": "not authenticated"}), 401)
    return uid, None

def _flat_msg(obj) -> str:
    if isinstance(obj, dict):
        # prefer 'message' string if present, else stringify dict
        if isinstance(obj.get("message"), str):
            return obj["message"]
        return pyjson.dumps(obj, ensure_ascii=False)
    return str(obj)

def _json_error(msg: str | dict, code: int = 400):
    return jsonify({"status": "error", "message": _flat_msg(msg)}), code

def _pick(body: dict, *paths, default=None):
    for p in paths:
        if isinstance(p, (list, tuple)):
            cur = body
            ok = True
            for k in p:
                if not (isinstance(cur, dict) and k in cur):
                    ok = False
                    break
                cur = cur[k]
            if ok and cur is not None:
                return cur
        else:
            if isinstance(body, dict) and p in body and body[p] is not None:
                return body[p]
    return default

def _pick_expiry_seconds(body) -> int | None:
    for k in ("expires_in", "expiresIn", "expiry", "ttl"):
        v = _pick(body, k, ("data", k))
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
        if isinstance(v, str) and v.isdigit():
            return int(v)
    return None

def _jwt_payload(token: str) -> dict | None:
    try:
        head, payload, *_ = token.split(".")
        padding = "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload + padding)
        return pyjson.loads(decoded.decode("utf-8"))
    except Exception:
        return None

def _jwt_sub(token: str) -> str | None:
    p = _jwt_payload(token)
    return p.get("sub") if isinstance(p, dict) else None

def _jwt_exp_to_dt(token: str) -> datetime | None:
    p = _jwt_payload(token)
    try:
        if p and "exp" in p:
            return datetime.utcfromtimestamp(int(p["exp"]))
    except Exception:
        pass
    return None


# ---------- Portfolio: Holdings (+ quotes for intraday change) ----------
@kotak_bp.get("/holdings")
def get_holdings():
    """
    GET /api/brokers/kotak/holdings[?raw=1]
    Uses new Kotak endpoint:
      GET <baseUrl>/portfolio/v1/holdings
    Headers:
      Auth: <final_token>
      Sid: <sid>
      neo-fin-key: neotradeapi
      accept: application/json
      Content-Type: application/x-www-form-urlencoded
    Returns the same normalized shape you already use in the UI.
    """
    uid, err = _require_user()
    if err:
        return err

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")

    # Need: final_token (trading), sid, and baseUrl (we stored in st.rid in /mpin-validate)
    if not (st.final_token and st.sid and st.rid):
        return _json_error("missing tokens/baseUrl; run Kotak init (TOTP + MPIN) first", 400)

    base_url = st.rid.rstrip("/")
    holdings_url = f"{base_url}/portfolio/v1/holdings"

    # New header spec (no Bearer Authorization here)
    base_headers = {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    try:
        # ---- fetch holdings (NEW endpoint) ----
        r = requests.get(holdings_url, headers=base_headers, timeout=30)
        ctype = r.headers.get("content-type", "")
        upstream = r.json() if "application/json" in ctype else {"raw": r.text}
        if r.status_code not in (200, 201):
            return jsonify({"status": "error", "code": r.status_code, "data": upstream}), r.status_code

        # ---- normalize rows (same logic as before) ----
        rows = []
        if isinstance(upstream, dict):
            # New API returns a list directly in "data"
            rows = upstream.get("data") or []
        if not isinstance(rows, list):
            rows = []

        def pick(d: dict, keys, default=None):
            for k in keys:
                v = d.get(k)
                if v is not None:
                    return v
            return default

        def num(x, default=0.0):
            try:
                if x is None or x == "":
                    return default
                return float(x)
            except Exception:
                return default

        # ---- gather neosymbols for intraday quotes (same as before) ----
        neos, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            seg = pick(row, ("exchangeSegment", "exchange", "segment"))
            tok = pick(row, ("exchangeIdentifier", "exchange_token", "token"))
            if isinstance(seg, str) and seg and (isinstance(tok, (str, int))) and str(tok):
                key = f"{seg.lower()}|{str(tok)}"
                if key not in seen:
                    seen.add(key)
                    neos.append(key)

        # ---- quotes (unchanged): GW quotes API still uses Bearer access_token ----
        quotes_map = {}
        if neos and st.access_token:
            try:
                encoded = "%2C".join(urlquote(n, safe="") for n in neos)
                quotes_url = f"{KOTAK_GW}/apim/quotes/1.0/quotes/neosymbol/{encoded}/all"
                q_headers = {
                    "Authorization": f"Bearer {st.access_token}",
                    "accept": "application/json",
                }
                qr = requests.get(quotes_url, headers=q_headers, timeout=30)
                if qr.status_code in (200, 201):
                    qjson = qr.json() if "application/json" in qr.headers.get("content-type", "") else None
                    if isinstance(qjson, list):
                        for q in qjson:
                            try:
                                exch = str(q.get("exchange", "")).lower()
                                tok  = str(q.get("exchange_token", "")).strip()
                                if not exch or not tok:
                                    continue
                                ltp  = num(q.get("ltp"))
                                chg  = num(q.get("change"))
                                pchg = num(q.get("per_change"))
                                if (chg == 0.0 or chg is None) and ltp:
                                    close = num((q.get("ohlc") or {}).get("close"))
                                    if close:
                                        chg = ltp - close
                                        pchg = (chg / close * 100.0) if close else 0.0
                                quotes_map[f"{exch}|{tok}"] = {"ltp": ltp, "change": chg, "per_change": pchg}
                            except Exception:
                                pass
            except Exception:
                pass

        # ---- compose normalized payload (unchanged fields) ----
        assets = []
        total_today_change = 0.0

        for row in rows:
            if not isinstance(row, dict):
                continue

            name   = pick(row, ("displaySymbol", "symbol", "instrumentName", "securityName", "tradingSymbol"), "")
            symbol = pick(row, ("symbol", "displaySymbol", "tradingSymbol"), name)

            qty    = num(pick(row, ("quantity", "netQty", "qty", "sellableQuantity")))
            price  = num(pick(row, ("closingPrice", "ltp", "lastPrice", "currentPrice", "price")))
            mkt    = num(pick(row, ("mktValue", "marketValue")))
            cost   = num(pick(row, ("holdingCost", "cost")))

            seg = pick(row, ("exchangeSegment", "exchange", "segment"))
            tok = pick(row, ("exchangeIdentifier", "exchange_token", "token"))
            qinfo = quotes_map.get(f"{str(seg).lower()}|{str(tok)}") if (seg is not None and tok is not None) else None

            if qinfo and num(qinfo.get("ltp")) > 0:
                price = num(qinfo.get("ltp"))
            if (mkt == 0.0 or mkt is None) and qty and price:
                mkt = qty * price
            if (price == 0.0 or price is None) and qty:
                price = mkt / qty if qty else 0.0

            value = round(mkt, 2)
            pnl   = round(value - cost, 2)
            pnl_pct = round((pnl / cost * 100.0), 2) if cost > 0 else None

            day_change = None
            day_change_pct = None
            if qinfo is not None:
                chg_abs = num(qinfo.get("change"))
                chg_pct = num(qinfo.get("per_change"))
                if chg_abs != 0.0:
                    day_change = round(qty * chg_abs, 2)
                    total_today_change += (qty * chg_abs)
                day_change_pct = chg_pct if chg_pct != 0.0 else None

            assets.append({
                "name": name or symbol,
                "symbol": symbol,
                "qty": qty,
                "price": round(price, 4),
                "value": value,
                "cost": round(cost, 2),
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "day_change": day_change,
                "day_change_pct": day_change_pct,
                "exchange": seg,
                "exchange_token": tok,
            })

        assets.sort(key=lambda a: a["value"], reverse=True)

        total_value = round(sum(a["value"] for a in assets), 2)
        total_cost  = round(sum(a.get("cost", 0.0) for a in assets), 2)
        total_pnl   = round(total_value - total_cost, 2)
        total_pnl_pct = round((total_pnl / total_cost * 100.0), 2) if total_cost > 0 else None

        with_intraday = [a for a in assets if a.get("day_change") is not None]
        best_asset_today = max(with_intraday, key=lambda a: a["day_change"]) if with_intraday else None
        worst_asset_today = min(with_intraday, key=lambda a: a["day_change"]) if with_intraday else None

        resp = {
            "status": "success",
            "asset_count": len(assets),
            "total_cost": total_cost,
            "total_value": total_value,
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
            "today_change": round(total_today_change, 2),
            "best_asset_today": best_asset_today,
            "worst_asset_today": worst_asset_today,
            "top_assets": assets[:5],
            "assets": assets,
        }

        if request.args.get("raw") in ("1", "true", "yes"):
            resp["raw"] = {"holdings": upstream, "quotes_keys": list(quotes_map.keys())}

        return jsonify(resp), 200

    except Exception as e:
        return _json_error(f"holdings fetch failed: {e}", 502)

@kotak_bp.post("/mpin-validate")
def kotak_mpin_validate():
    """
    Body: { mpin: "123456" }
    Calls: POST https://mis.kotaksecurities.com/login/1.0/tradeApiValidate
    Uses: Authorization (access token), sid, Auth(view token)
    Saves: final token (trading), sid, baseUrl -> st.rid (reuse), initialized_at
    """
    uid, err = _require_user()
    if err: return err

    data = request.get_json(force=True, silent=True) or {}
    mpin  = (data.get("mpin") or "").strip()
    if not mpin:
        return _json_error("mpin is required", 400)

    access_token = _get_saved_access_token(uid)
    if not access_token:
        return _json_error("Kotak access token not saved. Add broker first.", 400)

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.sid and st.view_token):
        return _json_error("Run TOTP login first", 400)

    url = f"{KOTAK_MIS}/login/1.0/tradeApiValidate"
    headers = {
        "Authorization": access_token,
        "neo-fin-key": "neotradeapi",
        "sid": st.sid,
        "Auth": st.view_token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = { "mpin": mpin }

    try:
        http_client = build_user_requests_session(uid, broker="kotak")
        r = http_client.post(url, headers=headers, json=payload, timeout=30)
        body = r.json() if "application/json" in r.headers.get("content-type","") else {"raw": r.text}
        if r.status_code not in (200, 201):
            return jsonify({"status": "failed", "message": _flat_msg(body)}), 401

        trade_token = _pick(body, ("data","token"), "token")
        sid         = _pick(body, ("data","sid"), "sid") or st.sid
        base_url    = _pick(body, ("data","baseUrl"), "baseUrl")  # keep for order routes

        if not trade_token:
            return jsonify({"status": "failed", "message": "missing trading token"}), 401

        from datetime import datetime as _dt
        now = _dt.utcnow()
        st.final_token = trade_token
        st.final_token_generated_at = now
        st.sid = sid
        # store baseUrl in rid slot (no schema change)
        if base_url:
            st.rid = base_url
        st.initialized_at = now
        db.session.commit()

        return jsonify({"status": "success", "sid": sid, "base_url": base_url or None})
    except Exception as e:
        return _json_error(str(e), 500)




@kotak_bp.post("/totp-login")
def kotak_totp_login():
    """
    Body: { mobileNumber: "+911234567890", ucc: "AB123", totp: "123456" }
    Calls: POST https://mis.kotaksecurities.com/login/1.0/tradeApiLogin
    Saves: view token -> st.view_token, sid -> st.sid
    """
    uid, err = _require_user()
    if err: return err

    data = request.get_json(force=True, silent=True) or {}
    mobile = (data.get("mobileNumber") or "").strip()
    ucc    = (data.get("ucc") or "").strip().upper()
    totp   = (data.get("totp") or "").strip()
    if not (mobile and ucc and totp):
        return _json_error("mobileNumber, ucc and totp are required", 400)

    access_token = _get_saved_access_token(uid)
    if not access_token:
        return _json_error("Kotak access token not saved. Add broker first.", 400)

    url = f"{KOTAK_MIS}/login/1.0/tradeApiLogin"
    headers = {
        "Authorization": access_token,
        "neo-fin-key": "neotradeapi",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = { "mobileNumber": mobile, "ucc": ucc, "totp": totp }

    try:
        http_client = build_user_requests_session(uid, broker="kotak")
        r = http_client.post(url, headers=headers, json=payload, timeout=30)
        body = r.json() if "application/json" in r.headers.get("content-type","") else {"raw": r.text}
        if r.status_code not in (200, 201):
            return jsonify({"status": "failed", "message": _flat_msg(body)}), 401

        view_token = _pick(body, ("data","token"), "token")
        sid        = _pick(body, ("data","sid"), "sid")
        if not (view_token and sid):
            return jsonify({"status": "failed", "message": "missing token or sid"}), 401

        st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
        from datetime import datetime as _dt
        now = _dt.utcnow()
        st.view_token, st.sid = view_token, sid
        st.view_token_generated_at = now
        st.initialized_at = None          # not fully initialized yet
        db.session.commit()

        return jsonify({"status": "success", "sid": sid})
    except Exception as e:
        return _json_error(str(e), 500)






# ====== ADD BELOW (inside server/brokers/kotak/kotak.py) =====================
# Order Book / Order History / Trade Book
# Normalized to your StdOrder / StdTrade shapes

# ---------- small helpers ----------
from datetime import datetime as _dt

def _k_require_user():
    uid = session.get("user_id")
    if not uid:
        return None, (jsonify({"error": "not authenticated"}), 401)
    return uid, None

def _k_json_error(msg: str, code: int = 400):
    return jsonify({"status": "error", "message": msg}), code

def _k_headers(st: BrokerAuthState) -> dict:
    # Per Kotak spec for these endpoints
    return {
        "Auth": st.final_token,            # trading token from /mpin-validate
        "Sid": st.sid,                     # session id
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }

def _k_base_url(st: BrokerAuthState) -> str:
    # You stored baseUrl from /mpin-validate into st.rid
    return (st.rid or "").rstrip("/")

def _k_fnum(x, default=None):
    try:
        if x in (None, "", "-"):
            return default
        return float(x)
    except Exception:
        return default

def _k_inum(x, default=0):
    try:
        if x in (None, "", "-"):
            return default
        return int(x)
    except Exception:
        return default

def _k_dt_iso(s: str | None) -> str | None:
    """
    Handles Kotak time strings like:
      "20-Jul-2025 20:21:42", "07-Oct-2022 13:04:14",
      "2025-10-31 13:04:14", "2025/10/31 13:04:14"
    """
    if not s:
        return None
    for fmt in (
        "%d-%b-%Y %H:%M:%S",
        "%d-%b-%y %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",   # NEW: slash format
    ):
        try:
            return _dt.strptime(s, fmt).isoformat()
        except Exception:
            continue
    return s  # fallback to raw if unknown format

def _k_map_order(row: dict) -> dict:
    side_raw = str(row.get("trnsTp", "")).upper()
    side = "BUY" if side_raw == "B" else ("SELL" if side_raw == "S" else "UNKNOWN")

    status_raw = (row.get("ordSt") or row.get("stat") or "").lower()
    std_status = {
        "open": "OPEN",
        "open pending": "OPEN",
        "trigger pending": "TRIGGERED",
        "partially filled": "PARTIALLY_FILLED",
        "complete": "FILLED",
        "rejected": "REJECTED",
        "cancelled": "CANCELLED",
        "after market order req received": "PENDING",
    }.get(status_raw, (row.get("ordSt") or "UNKNOWN").upper())

    qty_total  = _k_inum(row.get("qty"))
    filled_qty = _k_inum(row.get("fldQty"), 0)
    remaining  = max(qty_total - filled_qty, 0) if qty_total is not None else None

    # parse all candidate times → datetime
    dt_placed  = _k_try_parse_dt(row.get("ordDtTm"))
    dt_updated = _k_try_parse_dt(row.get("updtDtTm")) or _k_try_parse_dt(row.get("flDtTm"))
    dt_exch    = _k_try_parse_dt(row.get("exTm") or row.get("flDt"))

    dt_display = dt_updated or dt_placed or dt_exch  # ← use this to show in UI
    time_iso   = _k_to_iso_z(dt_display)             # e.g. 2025-11-01T06:42:03Z
    time_ts    = int(dt_display.timestamp() * 1000) if dt_display else None

    return {
        "order_id":           str(row.get("nOrdNo") or ""),
        "exchange_order_id":  row.get("exOrdId"),
        "symbol":             row.get("trdSym") or "",
        "tradingsymbol":      row.get("trdSym") or "",
        "instrument_key":     None,
        "exchange":           (row.get("exSeg") or "").upper(),
        "product_type":       row.get("prod") or row.get("ordGenTp"),
        "order_type":         row.get("prcTp"),
        "validity":           row.get("vldt"),
        "side":               side,
        "qty":                qty_total or 0,
        "filled_qty":         filled_qty,
        "remaining_qty":      remaining,
        "price":              _k_fnum(row.get("prc")),
        "avg_price":          _k_fnum(row.get("avgPrc")),
        "trigger_price":      _k_fnum(row.get("trgPrc")),
        "status":             std_status,

        # keep originals too (ISO+Z)
        "placed_at":          _k_to_iso_z(dt_placed),
        "updated_at":         _k_to_iso_z(dt_updated),

        # new robust fields for the table:
        "time":               time_iso,   # string ISO with Z
        "time_ts":            time_ts,    # number (ms since epoch)

        "remarks":            row.get("rejRsn") or row.get("msg"),
        "raw":                row,
    }

# ---------- StdTrade mapping (Kotak -> your FE shape) ----------
def _k_map_trade(row: dict) -> dict:
    """
    Fields (sample): nOrdNo, trdSym, qty, avgPrc, fldQty, exOrdId, exTm, prcTp, prod, ordDur, trnsTp
    """
    side = row.get("trnsTp")
    side = "BUY" if str(side).upper() == "B" else ("SELL" if str(side).upper() == "S" else "UNKNOWN")
    qty  = _k_inum(row.get("qty") or row.get("fldQty"), 0)
    px   = _k_fnum(row.get("avgPrc"), 0.0)

    return {
        "id":                 str(row.get("exOrdId") or row.get("nOrdNo") or ""),
        "broker":             "kotak",
        "order_id":           str(row.get("nOrdNo") or ""),
        "exchange_trade_id":  row.get("exOrdId"),
        "exchange_order_id":  row.get("exOrdId"),
        "side":               side,
        "exchange":           (row.get("exSeg") or "").upper(),
        "tradingsymbol":      row.get("trdSym"),
        "instrument_key":     None,   # not provided here
        "qty":                qty,
        "price":              px,
        "value":              round((qty or 0) * (px or 0.0), 2),
        "product":            row.get("prod"),
        "order_type":         row.get("prcTp"),
        "exchange_time":      _k_dt_iso(row.get("exTm") or row.get("flDtTm")),
        "created_at":         _k_dt_iso(row.get("flDt")),
        "updated_at":         None,
        "derivatives":        { "expiry": None, "option_type": None, "strike": None },
        "raw":                row,
    }

@kotak_bp.get("/orders")
def kotak_orders():
    """
    GET /api/brokers/kotak/orders[?include_history_time=true]
    - Reads Order Book
    - Normalizes rows
    - When time is missing and include_history_time=true, fetches Order History
      for that specific order and uses last flDtTm as display time.
    """
    uid, err = _k_require_user()
    if err:
        return err

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _k_json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    include_hist = request.args.get("include_history_time", "false").lower() in ("1", "true", "yes")

    url = f"{_k_base_url(st)}/quick/user/orders"
    try:
        r = requests.get(url, headers=_k_headers(st), timeout=25)
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

        if r.status_code not in (200, 201):
            return jsonify({"error": "failed", "status": r.status_code, "data": body}), 502

        rows = []
        if isinstance(body, dict):
            if str(body.get("stat")).lower() == "ok":
                rows = body.get("data") or []
            else:
                return jsonify({"total": 0, "by_status": {}, "orders": []}), 200
        if not isinstance(rows, list):
            rows = []

        # 1) map orders
        orders = []
        for x in rows:
            if not isinstance(x, dict):
                continue

            # Compute display time from book first
            time_from_book = _k_pick_time_from_book(x)

            mapped = _k_map_order(x)

            # If _k_map_order couldn't infer any time, use the book-derived one
            if not mapped.get("time"):
                mapped["time"] = time_from_book

            orders.append(mapped)

        # 2) (optional) patch missing times via Order History (one-by-one)
        if include_hist:
            hist_url = f"{_k_base_url(st)}/quick/order/history"
            headers = _k_headers(st)

            for o in orders:
                if o.get("time"):     # already have a time
                    continue
                nno = o.get("order_id")
                if not nno:
                    continue

                try:
                    payload = {"jData": pyjson.dumps({"nOrdNo": str(nno)})}
                    hr = requests.post(hist_url, headers=headers, data=payload, timeout=15)
                    if hr.status_code in (200, 201) and ("application/json" in (hr.headers.get("content-type") or "")):
                        hbody = hr.json()
                        if isinstance(hbody, dict) and str(hbody.get("stat")).lower() == "ok":
                            hrows = hbody.get("data") or []
                            if isinstance(hrows, list) and hrows:
                                last = hrows[-1]
                                t = last.get("flDtTm")
                                if t:
                                    iso = _k_dt_iso(t)
                                    # set display time and also updated_at if we don't have one
                                    o["time"] = iso or t
                                    if not o.get("updated_at"):
                                        o["updated_at"] = iso or t
                except Exception:
                    # ignore row-level failures
                    pass

        # 3) sort (updated_at -> placed_at -> time)
        def _key(o):
            return o.get("updated_at") or o.get("placed_at") or o.get("time") or ""

        orders.sort(key=_key, reverse=True)
        by_status: dict[str, int] = {}
        for o in orders:
            s = (o.get("status") or "UNKNOWN").upper()
            by_status[s] = by_status.get(s, 0) + 1

        # 4) by_status
        total = len(orders)
        by_status: dict[str, int] = {}
        for o in orders:
            s = (o.get("status") or "UNKNOWN").upper()
            by_status[s] = by_status.get(s, 0) + 1

        return jsonify({"total": total, "by_status": by_status, "orders": orders}), 200

    except requests.exceptions.RequestException as e:
        return _k_json_error(f"order book request failed: {e}", 502)
    except Exception as e:
        return _k_json_error(f"unexpected error: {e}", 500)

def _k_pick_time_from_book(row: dict) -> str | None:
    """
    Tries every reasonable place Kotak may put a timestamp in Order Book.
    Falls back to merging ordDt + ordTm. Returns ISO string when possible.
    """
    # Single timestamp fields (various shapes seen in wild)
    for k in ("ordDtTm", "crDtTm", "ordDateTime", "orderDateTime", "ordTimeStamp", "flDtTm"):
        v = row.get(k)
        if v:
            return _k_dt_iso(str(v))

    # Merge date + time if provided separately
    od, ot = row.get("ordDt"), row.get("ordTm")
    if od and ot:
        return _k_dt_iso(f"{od} {ot}")

    # Execution / exchange time as last fallback
    for k in ("exTm", "flDt"):
        v = row.get(k)
        if v:
            return _k_dt_iso(str(v))

    return None



# ── add under the other helpers ───────────────────────────────────────────────
from datetime import timezone as _tz

def _k_to_iso_z(dt: _dt | None) -> str | None:
    """Return ISO 8601 with 'Z' (UTC) for robust JS parsing."""
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz.utc)
    return dt.astimezone(_tz.utc).isoformat().replace("+00:00", "Z")

def _k_try_parse_dt(s: str | None) -> _dt | None:
    if not s:
        return None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return _dt.strptime(s, fmt).replace(tzinfo=_tz.utc)
        except Exception:
            continue
    # final fallback: try native fromisoformat (may lack tz)
    try:
        d = _dt.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=_tz.utc)
    except Exception:
        return None



# ---------- GET /api/brokers/kotak/orders/<nOrdNo>/history ----------
@kotak_bp.get("/orders/<nordno>/history")
def kotak_order_history(nordno: str):
    """
    Fetch Kotak Order History for a single order.
    Upstream requires POST with url-encoded jData: {"nOrdNo":"..."}
    """
    uid, err = _k_require_user()
    if err: return err

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _k_json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    url = f"{_k_base_url(st)}/quick/order/history"
    try:
        payload = { "jData": pyjson.dumps({"nOrdNo": str(nordno)}) }
        r = requests.post(url, headers=_k_headers(st), data=payload, timeout=25)
        ctype = r.headers.get("content-type", "")
        body = r.json() if "application/json" in ctype and r.content else {"raw": r.text}
        if r.status_code not in (200, 201):
            return jsonify({"error": "failed", "status": r.status_code, "data": body}), 400

        if isinstance(body, dict) and str(body.get("stat")).lower() != "ok":
            return jsonify({"error": "upstream", "data": body}), 400

        rows = (body.get("data") or []) if isinstance(body, dict) else []
        if not isinstance(rows, list):
            rows = []

        # History rows are stage snapshots; return as-is + a convenience mini-map
        # You can also map each to StdOrder-like if needed.
        hist = []
        for x in rows:
            if not isinstance(x, dict): 
                continue
            item = dict(x)
            # add ISO timestamp convenience
            item["flDtTm_iso"] = _k_dt_iso(x.get("flDtTm"))
            hist.append(item)

        return jsonify({"order_id": str(nordno), "history": hist}), 200

    except requests.exceptions.RequestException as e:
        return _k_json_error(f"order history request failed: {e}", 502)
    except Exception as e:
        return _k_json_error(f"unexpected error: {e}", 500)

# ---------- GET /api/brokers/kotak/trades ----------
@kotak_bp.get("/trades")
def kotak_trades():
    uid, err = _k_require_user()
    if err: return err

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _k_json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    url = f"{_k_base_url(st)}/quick/user/trades"
    try:
        r = requests.get(url, headers=_k_headers(st), timeout=25)
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

        if r.status_code not in (200, 201):
            return jsonify({"error": "failed", "status": r.status_code, "data": body}), 502

        rows = []
        if isinstance(body, dict):
            if str(body.get("stat")).lower() == "ok":
                rows = body.get("data") or []
            else:
                return jsonify({"trades": []}), 200
        if not isinstance(rows, list):
            rows = []

        trades = [_k_map_trade(x) for x in rows if isinstance(x, dict)]
        trades.sort(key=lambda t: (t.get("exchange_time") or ""), reverse=True)

        by_side = {"BUY": 0, "SELL": 0, "UNKNOWN": 0}
        for t in trades:
            by_side[t.get("side", "UNKNOWN")] = by_side.get(t.get("side", "UNKNOWN"), 0) + 1

        return jsonify({
            "total": len(trades),
            "by_side": by_side,
            "trades": trades
        }), 200

    except requests.exceptions.RequestException as e:
        return _k_json_error(f"trade book request failed: {e}", 502)
    except Exception as e:
        return _k_json_error(f"unexpected error: {e}", 500)




# ---------- Position mapping (Kotak -> FE shape) ----------
def _k_map_position(row: dict) -> dict:
    """
    Kotak position row fields (sample):
      actId, prod, exSeg, trdSym, sym, qty, buyAmt, sellAmt,
      flBuyQty, flSellQty, brdLtQty, posFlg, sqrFlg, lotSz, stkPrc, hsUpTm
    """
    def _num(x, d=0.0):
        try:
            if x in (None, "", "-"): return d
            return float(x)
        except Exception:
            return d

    def _int(x, d=0):
        try:
            if x in (None, "", "-"): return d
            return int(float(x))
        except Exception:
            return d

    net_qty   = _int(row.get("qty"))
    buy_qty   = _int(row.get("flBuyQty"))
    sell_qty  = _int(row.get("flSellQty"))
    buy_amt   = _num(row.get("buyAmt"))
    sell_amt  = _num(row.get("sellAmt"))
    lot_size  = _int(row.get("lotSz"), 1)
    is_open   = str(row.get("posFlg")).lower() in ("true", "y", "yes") or (net_qty != 0)

    return {
        # identity
        "account_id":      row.get("actId"),
        "product":         row.get("prod"),                     # CNC/MIS/NRML
        "exchange":        (row.get("exSeg") or "").upper(),    # e.g. NSE_CM
        "tradingsymbol":   row.get("trdSym") or row.get("sym"),
        "symbol":          row.get("sym") or row.get("trdSym"),

        # quantities / amounts
        "net_qty":         net_qty,
        "buy_qty":         buy_qty,
        "sell_qty":        sell_qty,
        "buy_amount":      round(buy_amt, 2),
        "sell_amount":     round(sell_amt, 2),

        # misc
        "board_lot_qty":   _int(row.get("brdLtQty"), lot_size),
        "square_off_flag": row.get("sqrFlg"),                   # "Y"/"N"
        "lot_size":        lot_size,
        "strike_price":    _num(row.get("stkPrc"), None),
        "updated_at":      _k_dt_iso(row.get("hsUpTm")),
        "raw":             row,
        # convenience booleans for FE filters
        "is_open":         bool(is_open),
    }




@kotak_bp.get("/positions")
def kotak_positions():
    """
    GET /api/brokers/kotak/positions?only_open=1&raw=1
    - Reads Kotak positions from <baseUrl>/quick/user/positions
    - Enriches with LTP from <baseUrl>/script-details/1.0/quotes/neosymbol/<q>[,%2C...] /all
      where q = <segment>|<token> (preferred) else <segment>|<pSymbol|trdSym|sym>
    - Computes buy_avg, sell_avg, cost_price, value, unrealized_pnl, and top cards
    """
    # --- auth/state ---
    uid, err = _require_user()
    if err:
        return err
    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    # script-details quotes requires the plain NEO API token (not Bearer)
    access_token = _get_saved_access_token(uid)
    if not access_token:
        return _json_error("Missing Kotak access token (NEO API token). Add broker first.", 400)

    base_url = (st.rid or "").rstrip("/")
    pos_url  = f"{base_url}/quick/user/positions"
    only_open = str(request.args.get("only_open", "")).lower() in ("1", "true", "yes")

    def _num(x, d=0.0):
        try:
            if x in (None, "", "-", "NA"): return d
            return float(x)
        except Exception:
            return d

    def _int(x, d=0):
        try:
            if x in (None, "", "-", "NA"): return d
            return int(float(x))
        except Exception:
            return d

    # ---- 1) positions ----
    try:
        r = requests.get(
            pos_url,
            headers={
                "Auth": st.final_token,
                "Sid": st.sid,
                "neo-fin-key": "neotradeapi",
                "accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=25,
        )
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}
        if r.status_code not in (200, 201):
            return jsonify({"error": "failed", "status": r.status_code, "data": body}), 502

        rows = []
        if isinstance(body, dict) and str(body.get("stat")).lower() == "ok":
            rows = body.get("data") or []
        if not isinstance(rows, list):
            rows = []
    except requests.exceptions.RequestException as e:
        return _json_error(f"position book request failed: {e}", 502)

    # ---- 2) build neosymbol queries (prefer seg|token) ----
    queries: list[str] = []
    seen = set()
    # keep both a “token key” and a “symbol key” so we can match whatever the API returns
    for row in rows:
        if not isinstance(row, dict):
            continue
        seg = str(row.get("exSeg") or row.get("exchangeSegment") or "").strip().lower()
        tok = str(row.get("tok") or row.get("exchangeIdentifier") or "").strip()
        sym_pref = (
            str(row.get("pSymbol") or "").strip()
            or str(row.get("trdSym") or "").strip()
            or str(row.get("sym") or "").strip()
        )
        # 1st choice: seg|token
        if seg and tok:
            key = f"{seg}|{tok}"
            if key not in seen:
                seen.add(key)
                queries.append(key)
        # fallback: seg|symbol
        elif seg and sym_pref:
            key = f"{seg}|{sym_pref}"
            if key not in seen:
                seen.add(key)
                queries.append(key)

    # ---- 3) fetch quotes in chunks, map by both token & symbol keys ----
    quotes_map: dict[str, dict] = {}  # keys like "nse_cm|17388" or "nse_cm|ADANIPOWER-EQ"
    if queries:
        from urllib.parse import quote as _q
        CHUNK = 40
        for i in range(0, len(queries), CHUNK):
            chunk = queries[i : i + CHUNK]
            encoded = "%2C".join(_q(q, safe="") for q in chunk)
            q_url = f"{base_url}/script-details/1.0/quotes/neosymbol/{encoded}/all"
            try:
                qr = requests.get(
                    q_url,
                    headers={"Authorization": access_token, "accept": "application/json"},
                    timeout=25,
                )
                if qr.status_code in (200, 201) and qr.content:
                    qctype = (qr.headers.get("content-type") or "").lower()
                    qjson = qr.json() if "application/json" in qctype else None
                    if isinstance(qjson, list):
                        for q in qjson:
                            try:
                                exch = str(q.get("exchange") or "").lower()
                                ex_tok = str(q.get("exchange_token") or "").strip()
                                pSym   = str(q.get("pSymbol") or "").strip()
                                ltp    = _num(q.get("ltp"), None)
                                chg    = _num(q.get("change"), None)
                                pchg   = _num(q.get("per_change"), None)

                                if exch and ltp is not None:
                                    # map by token (primary)
                                    if ex_tok:
                                        quotes_map[f"{exch}|{ex_tok}"] = {
                                            "ltp": ltp, "change": chg, "per_change": pchg
                                        }
                                    # also map by pSymbol (fallback)
                                    if pSym:
                                        quotes_map[f"{exch}|{pSym}"] = {
                                            "ltp": ltp, "change": chg, "per_change": pchg
                                        }
                            except Exception:
                                pass
            except Exception:
                # continue without this chunk
                pass

    # ---- 4) normalize + compute ----
    positions = []
    total_visible_net_qty = 0
    total_visible_notional = 0.0
    total_realized = 0.0
    total_unrealized = 0.0
    total_gross = 0.0

    for row in rows:
        if not isinstance(row, dict):
            continue

        seg = str(row.get("exSeg") or "").upper()  # for display
        seg_l = seg.lower()

        net_qty   = _int(row.get("qty"))
        buy_qty   = _int(row.get("flBuyQty"))
        sell_qty  = _int(row.get("flSellQty"))
        buy_amt   = _num(row.get("buyAmt"))
        sell_amt  = _num(row.get("sellAmt"))

        buy_avg  = round(buy_amt / buy_qty, 4) if buy_qty > 0 else 0.0
        sell_avg = round(sell_amt / sell_qty, 4) if sell_qty > 0 else 0.0
        cost_px  = buy_avg if net_qty >= 0 else (sell_avg or buy_avg)

        # Prefer quotes by token; fallback to pSymbol/trdSym/sym
        tok = str(row.get("tok") or row.get("exchangeIdentifier") or "").strip()
        pSym = (
            str(row.get("pSymbol") or "").strip()
            or str(row.get("trdSym") or "").strip()
            or str(row.get("sym") or "").strip()
        )

        qinfo = None
        if seg_l and tok and f"{seg_l}|{tok}" in quotes_map:
            qinfo = quotes_map.get(f"{seg_l}|{tok}")
        elif seg_l and pSym and f"{seg_l}|{pSym}" in quotes_map:
            qinfo = quotes_map.get(f"{seg_l}|{pSym}")

        ltp = _num(qinfo.get("ltp"), None) if isinstance(qinfo, dict) else None

        # value & PnL
        if ltp is not None and net_qty != 0:
            value = round(abs(net_qty) * ltp, 2)
            unrealized = round((ltp - cost_px) * net_qty, 2)
        else:
            value = round(abs(net_qty) * cost_px, 2) if net_qty != 0 else 0.0
            unrealized = None

        # aggregates for header cards
        total_visible_net_qty += net_qty
        total_visible_notional += round(abs(net_qty) * (ltp if ltp is not None else cost_px), 2)
        if unrealized is not None:
            total_unrealized += unrealized

        positions.append({
            "account_id": row.get("actId"),
            "product": row.get("prod"),
            "exchange": seg,
            "tradingsymbol": row.get("trdSym") or row.get("sym"),
            "symbol": row.get("sym") or row.get("trdSym"),
            "side": "LONG" if net_qty > 0 else ("SHORT" if net_qty < 0 else "-"),
            "net_qty": net_qty,
            "buy_avg": buy_avg,
            "sell_avg": sell_avg,
            "cost_price": cost_px,
            "ltp": ltp,
            "value": value,
            "realized_pnl": None,
            "unrealized_pnl": unrealized,
            "gross_pnl": unrealized,
            "product_raw": row.get("prod"),
            "exchange_token": tok or None,
            "raw": row if request.args.get("raw") in ("1", "true", "yes") else None,
            "is_open": bool(str(row.get("posFlg")).lower() in ("true", "y", "yes") or net_qty != 0),
        })

    # optional filter
    if only_open:
        positions = [p for p in positions if p.get("is_open")]

    # tidy & totals
    positions.sort(key=lambda p: (not p.get("is_open"), (p.get("symbol") or "")))

    totals = {
        "visible_net_qty": int(total_visible_net_qty),
        "visible_notional": round(total_visible_notional, 2),
        "realized_pnl": round(total_realized, 2),
        "unrealized_pnl": round(total_unrealized, 2),
        "gross_pnl": round(total_realized + total_unrealized, 2),
    }

    # raw debug if needed
    if request.args.get("raw") in ("1", "true", "yes"):
        return jsonify({
            "status": "success",
            "positions": positions,
            "totals": totals,
            "raw": {
                "positions_api": rows,
                "quotes_map_keys": list(quotes_map.keys()),
            },
        }), 200

    return jsonify({"status": "success", "positions": positions, "totals": totals}), 200




# ---------- GET/POST /api/brokers/kotak/limits ----------
@kotak_bp.route("/limits", methods=["GET", "POST"])
def kotak_limits():
    """
    GET/POST /api/brokers/kotak/limits?seg=ALL&exch=ALL&prod=ALL[&raw=1]
    Body (POST, optional): { "seg": "ALL|CASH|CUR|FO", "exch": "ALL|NSE|BSE", "prod": "ALL|NRML|CNC|MIS" }

    Returns:
      {
        "status": "success",
        "filters": { seg, exch, prod },
        "summary": { ...key margins normalized to numbers when possible... },
        "fields":  ["Category", "EntityId", ...],   # all headers/keys seen in upstream response
        "raw": { ...full upstream json... }         # only when ?raw=1
      }
    """
    # --- auth / state ---
    uid, err = _require_user()
    if err:
        return err
    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    base_url = (st.rid or "").rstrip("/")
    url = f"{base_url}/quick/user/limits"

    # --- inputs: allow GET query or POST JSON ---
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
    else:
        data = request.args or {}

    seg  = str(data.get("seg")  or "ALL").upper()
    exch = str(data.get("exch") or "ALL").upper()
    prod = str(data.get("prod") or "ALL").upper()
    want_raw = str(request.args.get("raw") or data.get("raw") or "").lower() in ("1", "true", "yes")

    # --- upstream call ---
    headers = {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    payload = { "jData": pyjson.dumps({"seg": seg, "exch": exch, "prod": prod}) }

    try:
        r = requests.post(url, headers=headers, data=payload, timeout=25)
    except requests.exceptions.RequestException as e:
        return _json_error(f"limits request failed: {e}", 502)

    ctype = (r.headers.get("content-type") or "").lower()
    body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

    # Handle upstream errors gracefully
    if r.status_code not in (200, 201):
        return jsonify({"status": "error", "code": r.status_code, "data": body}), r.status_code
    if isinstance(body, dict) and str(body.get("stat")).lower() not in ("ok", "success"):
        # Kotak often returns { stat: "Not_Ok", emsg, stCode }
        return jsonify({"status": "error", "data": body}), 400

    # --- normalize a compact summary for UI cards ---
    def _f(x):
        try:
            if x in (None, "", "-"): return None
            return float(x)
        except Exception:
            return None

    summary = {
        "category":              body.get("Category"),
        "entity_id":             body.get("EntityId"),
        "board_lot_limit":       _f(body.get("BoardLotLimit")),
        "collateral_value":      _f(body.get("CollateralValue")),
        "net":                   _f(body.get("Net")),
        "margin_used":           _f(body.get("MarginUsed")),
        "adhoc_margin":          _f(body.get("AdhocMargin")),
        "span_margin_present":   _f(body.get("SpanMarginPrsnt")),
        "exposure_margin_present": _f(body.get("ExposureMarginPrsnt")),
        "notional_cash":         _f(body.get("NotionalCash")),
        "unrealized_mtm":        _f(body.get("UnrealizedMtomPrsnt")),
        "realized_mtm":          _f(body.get("RealizedMtomPrsnt")),
        "special_margin":        _f(body.get("SpecialMarginPrsnt")),
        "premium_margin":        _f(body.get("PremiumPrsnt")),
        "var_margin":            _f(body.get("MarginVarPrsnt")),
        # include common extras if present
        "st_code":               body.get("stCode"),
        "stat":                  body.get("stat"),
    }

    # List all field names returned (what you called "all margin header")
    fields = sorted(list(body.keys())) if isinstance(body, dict) else []

    resp = {
        "status": "success",
        "filters": {"seg": seg, "exch": exch, "prod": prod},
        "summary": summary,
        "fields": fields,
    }
    if want_raw:
        resp["raw"] = body

    return jsonify(resp), 200



@kotak_bp.post("/margin")
def kotak_margin_check():
    """
    POST /api/brokers/kotak/margin
    Body JSON:
      {
        "instrument_key": "NSE_EQ|11536",
        "quantity": 1,
        "transaction_type": "BUY" | "SELL",
        "product": "CNC" | "NRML" | "MIS" | "MTF",
        "price": 0,                       # use 0 for MARKET orders
        "order_type": "LIMIT" | "MARKET",

        # Optional BO/CO fields (only sent if present)
        "slAbsOrTks": "Absolute" | "Ticks",
        "slVal": "5",
        "sqrOffAbsOrTks": "Absolute" | "Ticks",
        "sqrOffVal": "10",
        "trailSL": "Y" | "N",
        "trgPrc": "0",        # CO trigger price
        "tSLTks": "Y" | "N"
      }
    """
    uid, err = _require_user()
    if err:
        return err

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    data = request.get_json(force=True, silent=True) or {}
    instrument_key = str(data.get("instrument_key") or "").strip()
    if "|" not in instrument_key:
        return _json_error("instrument_key required (e.g. 'NSE_EQ|11536')", 400)

    raw_ex, tok = instrument_key.split("|", 1)
    raw_ex = raw_ex.strip().upper()
    tok = tok.strip()

    # --- Exchange → Kotak exSeg mapping ---
    def map_exseg(ex: str) -> str:
        ex = ex.upper()
        # CASH
        if ex.endswith("_EQ"):    # NSE_EQ, BSE_EQ
            return ex.replace("_EQ", "_cm").lower()
        # FO
        if ex.endswith("_FO") or ex.endswith("_FNO"):
            return ex.replace("_FNO", "_fo").replace("_FO", "_fo").lower()
        # CURRENCY (common aliases to Kotak)
        if ex in ("NCD_FO", "NSE_CD", "NSE_CDS", "NSE_CUR"):
            return "nse_cd"
        if ex in ("BCD_FO", "BSE_CD", "BSE_CDS", "BSE_CUR"):
            return "bse_cd"
        # MCX (if your account supports it via Kotak)
        if ex.startswith("MCX"):
            return "mcx_fo"
        return ex.lower()

    exSeg = map_exseg(raw_ex)

    # --- Product / order normalization ---
    product = str(data.get("product") or "CNC").upper()
    if product not in ("CNC", "MIS", "NRML", "MTF"):
        return _json_error("product must be one of CNC, MIS, NRML, MTF", 400)

    txn = str(data.get("transaction_type") or "BUY").upper()
    trnsTp = "B" if txn == "BUY" else "S"

    order_type = str(data.get("order_type") or "LIMIT").upper()
    prcTp = "MKT" if order_type == "MARKET" else "L"

    # Market order must send price "0"
    if prcTp == "MKT":
        price_str = "0"
    else:
        price_val = data.get("price", 0)
        try:
            price_str = f"{float(price_val):.2f}"
        except Exception:
            return _json_error("price must be a number for LIMIT orders", 400)

    qty = str(int(data.get("quantity") or 1))

    # --- jData payload (with optional BO/CO fields only if provided) ---
    jdata = {
        "brkName": "KOTAK",
        "brnchId": "ONLINE",
        "exSeg": exSeg,       # e.g., nse_cm / nse_fo / bse_cm / bse_fo / nse_cd / mcx_fo
        "prc": price_str,     # "0" for MARKET else limit price
        "prcTp": prcTp,       # L / MKT
        "prod": product,      # CNC / MIS / NRML / MTF
        "qty": qty,
        "tok": tok,
        "trnsTp": trnsTp,     # B / S
    }

    # Pass through optional BO/CO fields if present
    for opt in ("slAbsOrTks", "slVal", "sqrOffAbsOrTks", "sqrOffVal", "trailSL", "trgPrc", "tSLTks"):
        v = data.get(opt, None)
        if v not in (None, ""):
            jdata[opt] = str(v)

    url = f"{(st.rid or '').rstrip('/')}/quick/user/check-margin"
    headers = {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    try:
        r = requests.post(url, headers=headers, data={"jData": pyjson.dumps(jdata)}, timeout=25)
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

        if r.status_code not in (200, 201):
            return jsonify({"status": "error", "code": r.status_code, "data": body, "jData": jdata}), r.status_code

        # Kotak returns different keys depending on environment
        # Prefer reqdMrgn/avlMrgn, fall back to totMrgnUsd/avlCash
        def f(x, d=0.0):
            try:
                if x in (None, "", "-"): return d
                return float(x)
            except Exception:
                return d

        required = f(body.get("reqdMrgn", body.get("totMrgnUsd")))
        available = f(body.get("avlMrgn", body.get("avlCash")))
        deficit = f(body.get("insufFund", required - available))
        rms = body.get("rmsVldtd")

        return jsonify({
            "status": "success",
            "exchange_segment": exSeg,
            "product": product,
            "order_type": order_type,
            "transaction_type": txn,
            "required_margin": round(required, 2),
            "available_margin": round(available, 2),
            "deficit": round(max(deficit, 0.0), 2),
            "rms_validated": rms,
            "raw": body,
            "jData": jdata,   # keep for debugging on UI console
        }), 200

    except requests.exceptions.RequestException as e:
        return _json_error(f"margin check request failed: {e}", 502)
    except Exception as e:
        return _json_error(f"unexpected error: {e}", 500)





@kotak_bp.post("/order")
def kotak_place_order():
    """
    POST /api/brokers/kotak/order

    Body JSON:
      {
        "tradingsymbol": "RELIANCE-EQ",           # optional if instrument_key has a token
        "instrument_key": "NSE_EQ|11536",         # strongly recommended (we infer segment)
        "transaction_type": "BUY" | "SELL",
        "product": "CNC" | "MIS" | "NRML" | "MTF" | "PAYLATER",
        "order_type": "LIMIT" | "MARKET" | "SL-LMT" | "SL-MKT" | "SL" | "SL-M",
        "quantity": 1,
        "price": 2495.25,                         # 0 (or omit) for MARKET / SL-MKT
        "trigger_price": 2490.00,                 # required for SL / SL-LMT / SL-MKT
        "validity": "DAY" | "IOC",                # default DAY
        "amo": false,
        "exchange": "NSE_EQ"                      # optional hint if instrument_key not given

        # BO/CO passthrough if used:
        # "sot","slt","slv","sov","tlt","tsv"
      }

    Success: { "status":"success", "nOrdNo":"...", "raw":{...}, "jData":{...} }
    Error:   { "status":"error", "message":"...", "raw":{...}, "jData":{...} }
    """
    # --- auth / state ---
    uid, err = _require_user()
    if err:
        return err
    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return _json_error("Kotak not initialized; run TOTP + MPIN first.", 400)

    data = request.get_json(force=True, silent=True) or {}

    # ---------- helpers ----------
    def _map_exseg(ex: str | None) -> str | None:
        if not ex: return None
        ex = ex.upper().strip()
        if ex.endswith("_EQ"):                          # NSE_EQ/BSE_EQ
            return ex.replace("_EQ", "_cm").lower()
        if ex.endswith("_FO") or ex.endswith("_FNO"):   # NSE_FO/NSE_FNO/MCX_FNO
            return ex.replace("_FNO", "_fo").replace("_FO", "_fo").lower()
        if ex in ("NCD_FO", "NSE_CD", "NSE_CDS", "NSE_CUR"):
            return "nse_cd"
        if ex in ("BCD_FO", "BSE_CD", "BSE_CDS", "BSE_CUR"):
            return "bse_cd"
        if ex.startswith("MCX"):
            return "mcx_fo"
        return ex.lower()

    def _fnum(x, d=0.0):
        try:
            if x in (None, "", "-", "NA"): return d
            return float(x)
        except Exception:
            return d

    def _fmt(x) -> str:
        return f"{_fnum(x, 0.0):.2f}"

    # ---------- inputs ----------
    tradingsymbol = (data.get("tradingsymbol") or data.get("ts") or "").strip()
    instr_key_raw = (data.get("instrument_key") or "").strip().rstrip(",")
    exchange_hint = (data.get("exchange") or "").strip()

    txn = str(data.get("transaction_type") or "BUY").upper()
    if txn not in ("BUY", "SELL"):
        return _json_error("transaction_type must be BUY or SELL", 400)
    tt = "B" if txn == "BUY" else "S"

    product_in = str(data.get("product") or "CNC").upper()
    # allow UI "PAYLATER" to map to Kotak "MTF"
    if product_in == "PAYLATER":
        product_in = "MTF"
    if product_in not in ("CNC", "MIS", "NRML", "MTF"):
        return _json_error("product must be one of CNC, MIS, NRML, MTF", 400)

    ot_in = str(data.get("order_type") or "LIMIT").upper()
    # normalize UI variants → Kotak codes
    norm_map = {
        "LIMIT": "LIMIT",
        "MARKET": "MARKET",
        "SL": "SL",
        "SL-LMT": "SL",
        "SLM": "SL-M",
        "SL-M": "SL-M",
        "SL-MKT": "SL-M",
    }
    if ot_in not in norm_map:
        return _json_error("order_type must be LIMIT, MARKET, SL-LMT, SL-MKT (or SL/SL-M)", 400)
    ot = norm_map[ot_in]  # LIMIT | MARKET | SL | SL-M

    qty = int(_fnum(data.get("quantity"), 0))
    if qty <= 0:
        return _json_error("quantity must be > 0", 400)

    validity = str(data.get("validity") or "DAY").upper()
    if validity not in ("DAY", "IOC"):
        validity = "DAY"

    amo = bool(data.get("amo", False))

    price = _fnum(data.get("price"), 0.0)
    trigger = _fnum(data.get("trigger_price"), 0.0)
    if ot in ("SL", "SL-M") and trigger <= 0:
        return _json_error("trigger_price is required for stop-loss orders", 400)

    # ---------- infer exchange segment + token ----------
    es, token = None, None
    if "|" in instr_key_raw:
        raw_ex, token = instr_key_raw.split("|", 1)
        es = _map_exseg(raw_ex)
        token = (token or "").strip().rstrip(",")
    elif exchange_hint:
        es = _map_exseg(exchange_hint)

    if not es:
        return _json_error("Cannot infer exchange segment; provide exchange or instrument_key", 400)
    if not tradingsymbol and not token:
        return _json_error("Provide tradingsymbol or instrument_key with token", 400)

    # ---------- Kotak field mapping ----------
    pt = {"LIMIT": "L", "MARKET": "MKT", "SL": "SL", "SL-M": "SL-M"}[ot]
    pr = "0" if pt in ("MKT", "SL-M") else _fmt(price)    # MARKET/SL-M ignore price
    tp = _fmt(trigger if pt in ("SL", "SL-M") else 0.0)

    jdata = {
        "am": "YES" if amo else "NO",
        "dq": "0",
        "es": es,                           # e.g. nse_cm / nse_fo
        "mp": "0",
        "pc": product_in,                   # CNC/MIS/NRML/MTF
        "pf": "N",
        "pr": pr,                           # "0" for MARKET / SL-M
        "pt": pt,                           # L/MKT/SL/SL-M
        "qt": str(qty),
        "rt": validity,                     # DAY/IOC
        "tp": tp,                           # trigger for SL/SL-M else 0
        "tt": tt,                           # B/S
    }

    # Prefer tradingsymbol for RULE/MS; fallback to exSeg+tok when ts absent
    if tradingsymbol:
        jdata["ts"] = tradingsymbol
    else:
        jdata["exSeg"] = es
        jdata["tok"] = str(token)

    # Optional BO/CO passthroughs (only if provided)
    for k in ("sot", "slt", "slv", "sov", "tlt", "tsv"):
        v = data.get(k, None)
        if v not in (None, ""):
            jdata[k] = str(v)

    # ---------- upstream call ----------
    base_url = (st.rid or "").rstrip("/")
    url = f"{base_url}/quick/order/rule/ms/place"
    headers = {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    try:
        r = requests.post(url, headers=headers, data={"jData": pyjson.dumps(jdata)}, timeout=25)
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

        if r.status_code not in (200, 201):
            return jsonify({
                "status": "error",
                "code": r.status_code,
                "data": body,
                "jData": jdata
            }), r.status_code

        # Success shape: { stat:"Ok", stCode:200, nOrdNo:"..." }
        if isinstance(body, dict) and str(body.get("stat")).lower() in ("ok", "success"):
            return jsonify({
                "status": "success",
                "nOrdNo": str(body.get("nOrdNo") or ""),
                "raw": body,
                "jData": jdata
            }), 200

        # Error from Kotak (e.g., { stat:"Not_Ok", emsg:"...", stCode:1004 })
        return jsonify({
            "status": "error",
            "message": body.get("emsg") or "Order placement failed",
            "raw": body,
            "jData": jdata
        }), 400

    except requests.exceptions.RequestException as e:
        return _json_error(f"place order request failed: {e}", 502)
    except Exception as e:
        return _json_error(f"unexpected error: {e}", 500)



# --- CANCEL ORDER (regular only) ---------------------------------------------
@kotak_bp.post("/order/cancel")
def kotak_cancel_order():
    """
    POST /api/brokers/kotak/order/cancel
    Body JSON:
      { "order_id": "2511050000040101", "amo": false, "tradingsymbol": "TCS-EQ" }
    Notes:
      - For AMO cancellations, set amo=true AND pass tradingsymbol (ts) as required by Kotak.
      - Regular cancellations only (BO/CO use different endpoints).
    """
    # auth/state
    uid = session.get("user_id")
    if not uid:
        return jsonify({"status": "error", "message": "not authenticated"}), 401

    st: BrokerAuthState = get_or_create_auth_state(uid, "kotak")
    if not (st.final_token and st.sid and st.rid):
        return jsonify({"status": "error", "message": "Kotak not initialized; run TOTP + MPIN first."}), 400

    data = request.get_json(force=True, silent=True) or {}

    # accept any of these keys: order_id | nOrdNo | on
    order_id = (data.get("order_id")
                or data.get("nOrdNo")
                or data.get("on"))
    if not order_id:
        return jsonify({"status": "error", "message": "order_id (or nOrdNo/on) is required"}), 400

    amo = bool(data.get("amo", False))
    ts  = (data.get("tradingsymbol") or data.get("ts") or "").strip()

    # jData as per Kotak
    jdata = {
        "on": str(order_id),
        "am": "YES" if amo else "NO",
    }
    if amo:
        if not ts:
            return jsonify({"status": "error", "message": "tradingsymbol (ts) required for AMO cancellation"}), 400
        jdata["ts"] = ts

    url = f"{(st.rid or '').rstrip('/')}/quick/order/cancel"
    headers = {
        "Auth": st.final_token,
        "Sid": st.sid,
        "neo-fin-key": "neotradeapi",
        "accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    try:
        r = requests.post(url, headers=headers, data={"jData": pyjson.dumps(jdata)}, timeout=20)
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.json() if ("application/json" in ctype and r.content) else {"raw": r.text}

        if r.status_code not in (200, 201):
            return jsonify({"status": "error", "code": r.status_code, "data": body, "jData": jdata}), r.status_code

        # Success shape typically: { stat:"Ok", stCode:200, nOrdNo:"..." }
        if isinstance(body, dict) and str(body.get("stat")).lower() in ("ok", "success"):
            return jsonify({"status": "success", "nOrdNo": str(body.get("nOrdNo") or order_id), "raw": body}), 200

        # Upstream logical error (already cancelled/not found, etc.)
        return jsonify({"status": "error", "message": body.get("emsg") or "cancel failed", "raw": body}), 400

    except requests.exceptions.RequestException as e:
        return jsonify({"status": "error", "message": f"cancel request failed: {e}"}), 502
