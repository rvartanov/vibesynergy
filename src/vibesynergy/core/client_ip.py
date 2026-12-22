"""Who is on the other end of a request.

One helper for every place that needs the visitor's address (login log, failed-attempt
limits, security mails). Behind a reverse proxy the socket peer is the proxy; the visitor is
in ``X-Forwarded-For``, but only the part the trusted proxies wrote can be believed. So the
chain is walked from the peer towards the visitor, one hop at a time, and only while the
current hop is a trusted proxy (``[server] trusted_proxies``, CIDR ranges). The first address
that is not trusted is the client. A peer that is not trusted is the client itself, whatever
headers it sends. No lookup of any kind leaves the machine.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping
from typing import Any

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

DEFAULT_TRUSTED_PROXIES = ("127.0.0.1/32", "::1/128")
_MAX = 64  # what the audit log and the limiter keep of an address


def parse_networks(values: Iterable[Any]) -> tuple[IPNetwork, ...]:
    """CIDR ranges (or single addresses) to networks. Raises ValueError on a bad entry."""
    out: list[IPNetwork] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"not an address range: {value!r}")
        out.append(ipaddress.ip_network(value.strip(), strict=False))
    return tuple(out)


def trusted_networks(server: Mapping[str, Any]) -> tuple[IPNetwork, ...]:
    """``[server] trusted_proxies``; the local machine when the setting is absent."""
    raw = server.get("trusted_proxies")
    return parse_networks(DEFAULT_TRUSTED_PROXIES if raw is None else raw)


def _address(text: str) -> IPAddress | None:
    value = text.strip().strip('"')
    if value.startswith("["):  # [v6] or [v6]:port
        value = value[1:].split("]", 1)[0]
    elif value.count(":") == 1:  # v4:port
        value = value.split(":", 1)[0]
    value = value.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return ip.ipv4_mapped
    return ip


def _trusted(ip: IPAddress, networks: Iterable[IPNetwork]) -> bool:
    return any(ip.version == net.version and ip in net for net in networks)


def client_address(
    peer: str | None,
    headers: Mapping[str, str],
    networks: Iterable[IPNetwork],
) -> str:
    """The visitor's address as text, "" when there is no peer at all."""
    networks = tuple(networks)
    peer_ip = _address(peer or "")
    if peer_ip is None:
        return (peer or "")[:_MAX]
    if not _trusted(peer_ip, networks):
        return str(peer_ip)
    forwarded = [p for p in headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if not forwarded:
        real = _address(headers.get("x-real-ip", ""))
        return str(real if real is not None else peer_ip)
    current = peer_ip
    for entry in reversed(forwarded):
        if not _trusted(current, networks):
            break
        ip = _address(entry)
        if ip is None:  # garbage from a hop we trusted: stop at the last good address
            break
        current = ip
    return str(current)


def count_key(address: str) -> str:
    """What the limits count for an address: IPv4 as it is, IPv6 by its /64 network. One IPv6
    connection usually has a whole /64, so a new address inside it is not a new visitor."""
    ip = _address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return address if ip is None else str(ip)


_INTERNAL = tuple(
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "100.64.0.0/10",  # shared space, also used by tailnets
        "0.0.0.0/32",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "::/128",
    )
)


def is_internal(address: str) -> bool:
    """Loopback, private, link-local or shared (tailnet) address, or none at all: a proxy
    of your own server, not a visitor."""
    ip = _address(address)
    return ip is None or _trusted(ip, _INTERNAL)


_SYSTEMS = (
    ("iPhone", re.compile(r"iPhone")),
    ("iPad", re.compile(r"iPad")),
    ("Android", re.compile(r"Android")),
    ("Windows", re.compile(r"Windows")),
    ("Mac", re.compile(r"Macintosh|Mac OS X")),
    ("ChromeOS", re.compile(r"CrOS")),
    ("Linux", re.compile(r"Linux|X11")),
)
_BROWSERS = (
    ("Edge", re.compile(r"Edg(?:e|A|iOS)?/")),
    ("Opera", re.compile(r"OPR/|Opera")),
    ("Firefox", re.compile(r"Firefox/|FxiOS/")),
    ("Chrome", re.compile(r"Chrome/|CriOS/|Chromium/")),
    ("Safari", re.compile(r"Safari/")),
)


def describe_agent(agent: str | None) -> str:
    """ "iPhone · Safari": device and browser from a User-Agent, "" when neither is clear."""
    text = agent or ""
    system = next((name for name, rx in _SYSTEMS if rx.search(text)), "")
    browser = next((name for name, rx in _BROWSERS if rx.search(text)), "")
    return " · ".join(part for part in (system, browser) if part)


_PROXY = {
    "nl": "via de proxy van je server (adres onbekend)",
    "en": "via your server's proxy (address unknown)",
}


def describe_source(address: str, agent: str | None, lang: str = "en") -> str:
    """Where a security mail says the action came from: the address and the device, or,
    when only a proxy of your own server was seen, that the address is unknown."""
    where = _PROXY["nl" if lang == "nl" else "en"] if is_internal(address) else address
    device = describe_agent(agent)
    return f"{where} ({device})" if device else where
