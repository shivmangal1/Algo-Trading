from __future__ import annotations

import ipaddress
import os
import re
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3 import PoolManager


def get_assigned_outbound_ip(user_id: int | None = None, broker: str | None = None,
                             *, username: str | None = None) -> str | None:
    """Return an optional source IPv4 configured for outbound broker traffic.

    Most deployments have a single egress route and must let the operating
    system select the local source address.  Explicit binding is only needed
    on multi-homed hosts, so the setting must remain optional.
    """
    account = username if username is not None else os.getenv("DASHBOARD_ACCOUNT_USERNAME", "")
    account_key = re.sub(r"[^A-Z0-9_]", "_", account.strip().upper())
    normalized_broker = (broker or "").strip().lower()
    broker_key = re.sub(r"[^A-Z0-9_]", "_", normalized_broker.upper())
    value = (
        (os.getenv(f"BROKER_OUTBOUND_IP_{account_key}_{broker_key}") if account_key and broker_key else None)
        or (os.getenv(f"BROKER_OUTBOUND_IP_{account_key}") if account_key else None)
        or os.getenv("BROKER_OUTBOUND_IP")
        or os.getenv("SHIV_OUTBOUND_IP")  # Backwards compatibility.
        or ""
    ).strip()
    if normalized_broker == "kotak":
        required = (os.getenv("KOTAK_REQUIRED_OUTBOUND_IP") or "").strip()
        if required and value and value != required:
            raise RuntimeError(
                f"Kotak outbound IP mismatch: configured {value}, required {required}"
            )
    if not value:
        return None
    address = ipaddress.ip_address(value)
    if address.version != 4:
        raise ValueError("BROKER_OUTBOUND_IP must be an IPv4 address")
    return value


# Zerodha accepts orders only from the IPs registered in the Kite developer console. Windows prefers IPv6, whose
# address changes by itself, so Zerodha traffic is kept on IPv4: an IPv6 socket cannot bind to this address, and
# urllib3 then goes on to the broker's IPv4 address.
ANY_IPV4 = "0.0.0.0"


class SourceAddressAdapter(HTTPAdapter):
    """Force requests/urllib3 TCP connections to originate from one local IP."""

    def __init__(self, source_ip: str, *args: Any, **kwargs: Any) -> None:
        self.source_address = (source_ip, 0)
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any) -> None:
        pool_kwargs["source_address"] = self.source_address
        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs,
        )

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any):
        proxy_kwargs["source_address"] = self.source_address
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def configure_requests_session(session: requests.Session, user_id: int | None = None,
                               broker: str | None = None, *, username: str | None = None) -> requests.Session:
    source_ip = get_assigned_outbound_ip(user_id, broker, username=username)
    if source_ip:
        # A proxy would change the broker-visible source address.
        session.trust_env = False
        adapter = SourceAddressAdapter(source_ip)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
    elif (broker or "").strip().lower() == "zerodha":
        session.mount("https://", SourceAddressAdapter(ANY_IPV4))
    return session


def build_user_requests_session(user_id: int | None = None, broker: str | None = None,
                               *, username: str | None = None) -> requests.Session:
    return configure_requests_session(requests.Session(), user_id, broker, username=username)


def configure_kite_client(client: Any, *, username: str | None = None) -> Any:
    configure_requests_session(client.reqsession, broker="zerodha", username=username)
    return client
