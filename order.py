import os
import time
import uuid
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv

from networking import build_user_requests_session, get_assigned_outbound_ip


load_dotenv()


class OrderError(Exception):
    pass


class ValidationError(OrderError):
    pass


class BrokerAPIError(OrderError):
    pass


class DuplicateOrderError(OrderError):
    pass


class OrderManger:
    BASE_URL = "https://api.kite.trade"
    PLACE_ORDER_FIELDS = {
        "tradingsymbol",
        "exchange",
        "transaction_type",
        "order_type",
        "quantity",
        "product",
        "price",
        "trigger_price",
        "disclosed_quantity",
        "validity",
        "validity_ttl",
        "iceberg_legs",
        "iceberg_quantity",
        "auction_number",
        "market_protection",
        "autoslice",
        "tag",
    }
    MODIFY_ORDER_FIELDS = {
        "order_type",
        "quantity",
        "price",
        "trigger_price",
        "disclosed_quantity",
        "validity",
        "parent_order_id",
        "market_protection",
    }
    VALID_VARIETIES = {"regular", "amo", "co", "iceberg", "auction"}
    VALID_TRANSACTION_TYPES = {"BUY", "SELL"}
    VALID_ORDER_TYPES = {"MARKET", "LIMIT", "SL", "SL-M"}
    VALID_PRODUCTS = {"MIS", "CNC", "NRML", "MTF"}
    VALID_VALIDITIES = {"DAY", "IOC", "TTL"}
    VALID_EXCHANGES = {"NSE", "BSE", "NFO", "BFO", "CDS", "BCD", "MCX"}

    def __init__(
        self,
        broker: str,
        api_key: str,
        access_token: str,
        paper_mode: bool = True,
        timeout: int = 10,
        cooldown_seconds: int = 2,
    ) -> None:
        self.broker = broker.lower().strip()
        self.api_key = api_key.strip()
        self.paper_mode = paper_mode
        self.timeout = timeout
        self.cooldown_seconds = cooldown_seconds
        self.access_token = access_token.strip()
        self._recent_orders: Dict[str, float] = {}
        self.http = build_user_requests_session(broker=self.broker)

    def place_order(self, order: Dict[str, Any]) -> Dict[str, Any]:
        self.validate_order(order)

        dedupe_key = self._build_dedupe_key(order)
        self._check_duplicate(dedupe_key)

        variety = self._normalize_variety(order.get("variety", "regular"))
        payload = self._build_place_payload(order)

        if self.paper_mode:
            self._recent_orders[dedupe_key] = time.time()
            return {
                "ok": True,
                "paper_mode": True,
                "broker": self.broker,
                "order_id": f"PAPER-{uuid.uuid4().hex[:10]}",
                "variety": variety,
                "payload": payload,
                "message": "Paper trade only. No live order sent.",
            }

        data = self._request("POST", f"/orders/{variety}", payload=payload)
        self._recent_orders[dedupe_key] = time.time()
        return self._success_response(data, paper_mode=False, variety=variety)

    def modify_order(
        self,
        order_id: str,
        updates: Dict[str, Any],
        variety: str = "regular",
    ) -> Dict[str, Any]:
        if not order_id:
            raise ValidationError("order_id is required")
        if not updates:
            raise ValidationError("updates are required to modify an order")

        variety = self._normalize_variety(variety)
        payload = self._build_modify_payload(updates)

        if self.paper_mode:
            return {
                "ok": True,
                "paper_mode": True,
                "broker": self.broker,
                "order_id": order_id,
                "variety": variety,
                "payload": payload,
                "message": "Paper mode only. No live modify sent.",
            }

        data = self._request("PUT", f"/orders/{variety}/{order_id}", payload=payload)
        return self._success_response(data, paper_mode=False, variety=variety)

    def cancel_order(
        self,
        order_id: str,
        variety: str = "regular",
        parent_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not order_id:
            raise ValidationError("order_id is required")

        variety = self._normalize_variety(variety)
        payload = {}
        if parent_order_id:
            payload["parent_order_id"] = parent_order_id

        if self.paper_mode:
            return {
                "ok": True,
                "paper_mode": True,
                "broker": self.broker,
                "order_id": order_id,
                "variety": variety,
                "payload": payload,
                "message": "Paper mode only. No live cancel sent.",
            }

        data = self._request("DELETE", f"/orders/{variety}/{order_id}", payload=payload or None)
        return self._success_response(data, paper_mode=False, variety=variety)

    def get_orders(self) -> Dict[str, Any]:
        if self.paper_mode:
            return self._paper_list_response("orders")

        data = self._request("GET", "/orders")
        return self._list_response(data, key="orders")

    def get_order_history(self, order_id: str) -> Dict[str, Any]:
        if not order_id:
            raise ValidationError("order_id is required")

        if self.paper_mode:
            return self._paper_list_response("history", order_id=order_id)

        data = self._request("GET", f"/orders/{order_id}")
        return self._list_response(data, key="history", order_id=order_id)

    def get_trades(self) -> Dict[str, Any]:
        if self.paper_mode:
            return self._paper_list_response("trades")

        data = self._request("GET", "/trades")
        return self._list_response(data, key="trades")

    def get_order_trades(self, order_id: str) -> Dict[str, Any]:
        if not order_id:
            raise ValidationError("order_id is required")

        if self.paper_mode:
            return self._paper_list_response("trades", order_id=order_id)

        data = self._request("GET", f"/orders/{order_id}/trades")
        return self._list_response(data, key="trades", order_id=order_id)

    def validate_order(self, order: Dict[str, Any]) -> None:
        required_fields = [
            "tradingsymbol",
            "exchange",
            "transaction_type",
            "order_type",
            "quantity",
            "product",
        ]

        for field in required_fields:
            if order.get(field) in (None, ""):
                raise ValidationError(f"Missing required field: {field}")

        variety = self._normalize_variety(order.get("variety", "regular"))
        order_type = str(order["order_type"]).upper()
        transaction_type = str(order["transaction_type"]).upper()
        product = str(order["product"]).upper()
        exchange = str(order["exchange"]).upper()
        validity = str(order.get("validity", "DAY")).upper()

        if variety not in self.VALID_VARIETIES:
            raise ValidationError(f"Unsupported variety: {variety}")
        if transaction_type not in self.VALID_TRANSACTION_TYPES:
            raise ValidationError("transaction_type must be BUY or SELL")
        if order_type not in self.VALID_ORDER_TYPES:
            raise ValidationError("order_type must be MARKET, LIMIT, SL, or SL-M")
        if product not in self.VALID_PRODUCTS:
            raise ValidationError("product must be MIS, CNC, NRML, or MTF")
        if exchange not in self.VALID_EXCHANGES:
            raise ValidationError("exchange must be one of NSE, BSE, NFO, BFO, CDS, BCD, MCX")
        if validity not in self.VALID_VALIDITIES:
            raise ValidationError("validity must be DAY, IOC, or TTL")

        self._validate_positive_int(order["quantity"], "quantity")

        if order_type == "LIMIT" and order.get("price") is None:
            raise ValidationError("LIMIT order requires price")
        if order_type in {"SL", "SL-M"} and order.get("trigger_price") is None:
            raise ValidationError("SL/SL-M order requires trigger_price")
        if validity == "TTL" and order.get("validity_ttl") is None:
            raise ValidationError("TTL validity requires validity_ttl")

        if order.get("disclosed_quantity") is not None:
            self._validate_non_negative_int(order["disclosed_quantity"], "disclosed_quantity")
        if order.get("validity_ttl") is not None:
            self._validate_positive_int(order["validity_ttl"], "validity_ttl")
        if order.get("iceberg_legs") is not None:
            legs = self._validate_positive_int(order["iceberg_legs"], "iceberg_legs")
            if not 2 <= legs <= 50:
                raise ValidationError("iceberg_legs must be between 2 and 50")
        if order.get("iceberg_quantity") is not None:
            self._validate_positive_int(order["iceberg_quantity"], "iceberg_quantity")
        if order.get("market_protection") is not None:
            self._validate_market_protection(order["market_protection"])
        if order.get("tag") is not None:
            tag = str(order["tag"])
            if len(tag) > 20 or not tag.replace("_", "").replace("-", "").isalnum():
                raise ValidationError("tag must be alphanumeric and at most 20 characters")

    def _build_headers(self) -> Dict[str, str]:
        if self.broker == "zerodha":
            return {
                "X-Kite-Version": "3",
                "Authorization": f"token {self.api_key}:{self.access_token}",
            }
        raise BrokerAPIError(f"Unsupported broker: {self.broker}")

    def _build_place_payload(self, order: Dict[str, Any]) -> Dict[str, Any]:
        payload = self._filtered_payload(order, self.PLACE_ORDER_FIELDS)
        payload["tradingsymbol"] = str(order["tradingsymbol"])
        payload["exchange"] = str(order["exchange"]).upper()
        payload["transaction_type"] = str(order["transaction_type"]).upper()
        payload["order_type"] = str(order["order_type"]).upper()
        payload["quantity"] = self._validate_positive_int(order["quantity"], "quantity")
        payload["product"] = str(order["product"]).upper()
        payload["validity"] = str(order.get("validity", "DAY")).upper()
        self._apply_market_protection(payload)
        return self._normalize_payload(payload)

    def _build_modify_payload(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        unknown_fields = sorted(set(updates) - self.MODIFY_ORDER_FIELDS)
        if unknown_fields:
            raise ValidationError(
                f"Unsupported modify fields: {', '.join(unknown_fields)}"
            )

        payload = self._filtered_payload(updates, self.MODIFY_ORDER_FIELDS)
        if not payload:
            raise ValidationError("No valid modify fields supplied")

        if "quantity" in payload:
            payload["quantity"] = self._validate_positive_int(payload["quantity"], "quantity")
        if "disclosed_quantity" in payload:
            payload["disclosed_quantity"] = self._validate_non_negative_int(
                payload["disclosed_quantity"], "disclosed_quantity"
            )
        if "order_type" in payload:
            payload["order_type"] = str(payload["order_type"]).upper()
            if payload["order_type"] not in self.VALID_ORDER_TYPES:
                raise ValidationError("order_type must be MARKET, LIMIT, SL, or SL-M")
        if "validity" in payload:
            payload["validity"] = str(payload["validity"]).upper()
            if payload["validity"] not in self.VALID_VALIDITIES:
                raise ValidationError("validity must be DAY, IOC, or TTL")

        if payload.get("market_protection") is not None:
            self._validate_market_protection(payload["market_protection"])
        self._apply_market_protection(payload)
        return self._normalize_payload(payload)

    def _apply_market_protection(self, payload: Dict[str, Any]) -> None:
        # Zerodha rejects unprotected API market orders, including SL-M orders.
        if self.broker == "zerodha" and payload.get("order_type") in {"MARKET", "SL-M"}:
            protection = payload.get("market_protection")
            payload["market_protection"] = -1 if protection is None or int(protection) == 0 else int(protection)

    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.BASE_URL}{path}"
        headers = self._build_headers()
        self._log("REQUEST", {"method": method, "url": url, "payload": payload})

        try:
            response = self.http.request(
                method=method,
                url=url,
                headers=headers,
                params=payload if method == "GET" else None,
                data=payload if method in {"POST", "PUT", "DELETE"} else None,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise BrokerAPIError(f"Network/API error while calling Zerodha: {exc}") from exc

        self._log(
            "RESPONSE",
            {"status_code": response.status_code, "body": response.text},
        )

        try:
            data = response.json()
        except ValueError as exc:
            raise BrokerAPIError(f"Broker returned non-JSON response: {response.text}") from exc

        if response.status_code not in (200, 201) or data.get("status") != "success":
            message = data.get("message") or response.text
            raise BrokerAPIError(
                f"Broker request failed. Status={response.status_code}, Message={message}"
            )

        return data

    def _success_response(
        self,
        data: Dict[str, Any],
        *,
        paper_mode: bool,
        variety: Optional[str] = None,
    ) -> Dict[str, Any]:
        response = {
            "ok": True,
            "paper_mode": paper_mode,
            "broker": self.broker,
            "order_id": self._extract_order_id(data),
            "raw": data,
        }
        if variety:
            response["variety"] = variety
        return response

    def _list_response(
        self,
        data: Dict[str, Any],
        *,
        key: str,
        order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        response = {
            "ok": True,
            "paper_mode": False,
            "broker": self.broker,
            key: data.get("data", []),
            "raw": data,
        }
        if order_id:
            response["order_id"] = order_id
        return response

    def _paper_list_response(
        self,
        key: str,
        order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        response = {
            "ok": True,
            "paper_mode": True,
            "broker": self.broker,
            key: [],
            "message": "Paper mode only. No live request sent.",
        }
        if order_id:
            response["order_id"] = order_id
        return response

    def _extract_order_id(self, data: Dict[str, Any]) -> Optional[str]:
        if isinstance(data, dict):
            return data.get("data", {}).get("order_id")
        return None

    def _normalize_variety(self, variety: str) -> str:
        normalized = str(variety).lower().strip()
        if normalized not in self.VALID_VARIETIES:
            raise ValidationError(
                f"variety must be one of: {', '.join(sorted(self.VALID_VARIETIES))}"
            )
        return normalized

    def _build_dedupe_key(self, order: Dict[str, Any]) -> str:
        return "|".join(
            [
                str(order.get("tradingsymbol", "")),
                str(order.get("exchange", "")),
                str(order.get("transaction_type", "")),
                str(order.get("order_type", "")),
                str(order.get("quantity", "")),
                str(order.get("product", "")),
                str(order.get("variety", "regular")),
            ]
        )

    def _check_duplicate(self, dedupe_key: str) -> None:
        last_time = self._recent_orders.get(dedupe_key)
        now = time.time()
        if last_time and (now - last_time) < self.cooldown_seconds:
            raise DuplicateOrderError(
                f"Duplicate order blocked within {self.cooldown_seconds} seconds"
            )

    def _filtered_payload(self, data: Dict[str, Any], allowed_fields: set[str]) -> Dict[str, Any]:
        return {key: value for key, value in data.items() if key in allowed_fields and value is not None}

    def _normalize_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        normalized: Dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, bool):
                normalized[key] = "true" if value else "false"
            else:
                normalized[key] = value
        return normalized

    def _validate_positive_int(self, value: Any, field_name: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{field_name} must be an integer") from exc
        if parsed <= 0:
            raise ValidationError(f"{field_name} must be greater than 0")
        return parsed

    def _validate_non_negative_int(self, value: Any, field_name: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{field_name} must be an integer") from exc
        if parsed < 0:
            raise ValidationError(f"{field_name} must be greater than or equal to 0")
        return parsed

    def _validate_market_protection(self, value: Any) -> None:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError("market_protection must be an integer") from exc
        if parsed != -1 and not 0 <= parsed <= 100:
            raise ValidationError("market_protection must be -1 or between 0 and 100")

    def _log(self, label: str, data: Dict[str, Any]) -> None:
        print(f"[{label}] {data}")


OrderManager = OrderManger


if __name__ == "__main__":
    api_key = os.getenv("ZERODHA_API_KEY", "")
    access_token = os.getenv("ZERODHA_ACCESS_TOKEN", "")

    manager = OrderManger(
        broker="zerodha",
        api_key=api_key,
        access_token=access_token,
        paper_mode=True,
        timeout=10,
        cooldown_seconds=3,
    )

    sample_order = {
        "tradingsymbol": "ACC",
        "exchange": "NSE",
        "transaction_type": "BUY",
        "order_type": "MARKET",
        "quantity": 1,
        "product": "MIS",
        "validity": "DAY",
        "variety": "regular",
        "tag": "test_order",
    }

    try:
        placed = manager.place_order(sample_order)
        print("PLACE RESULT:", placed)
        print("ORDERS:", manager.get_orders())
        print("TRADES:", manager.get_trades())
    except Exception as exc:
        print("ORDER ERROR:", exc)
