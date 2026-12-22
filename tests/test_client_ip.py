"""Who is on the other end of a request: trusted proxy ranges, the X-Forwarded-For walk,
spoofing attempts, and the source line in security mails. Synthetic addresses only
(documentation ranges)."""

from __future__ import annotations

import pytest

from vibesynergy.core.client_ip import (
    client_address,
    count_key,
    describe_agent,
    describe_source,
    is_internal,
    parse_networks,
    trusted_networks,
)

LOCAL = trusted_networks({})
BEHIND_TWO = parse_networks(["127.0.0.1/32", "::1/128", "198.51.100.0/24"])


def xff(value: str) -> dict[str, str]:
    return {"x-forwarded-for": value}


def test_default_trusts_only_the_local_machine() -> None:
    assert [str(n) for n in LOCAL] == ["127.0.0.1/32", "::1/128"]
    assert client_address("127.0.0.1", xff("192.0.2.10"), LOCAL) == "192.0.2.10"
    assert client_address("::1", xff("2001:db8::5"), LOCAL) == "2001:db8::5"
    assert client_address("127.0.0.1", {}, LOCAL) == "127.0.0.1"


def test_an_untrusted_peer_cannot_choose_its_address() -> None:
    headers = {**xff("192.0.2.99"), "x-real-ip": "192.0.2.98"}
    assert client_address("203.0.113.7", headers, LOCAL) == "203.0.113.7"
    assert client_address("203.0.113.7", headers, BEHIND_TWO) == "203.0.113.7"


def test_a_visitor_cannot_prepend_addresses_to_the_chain() -> None:
    # The visitor sent "192.0.2.1"; the proxy appended the real peer.
    chain = xff("192.0.2.1, 192.0.2.50")
    assert client_address("127.0.0.1", chain, LOCAL) == "192.0.2.50"


def test_several_proxy_hops_are_walked_while_each_is_trusted() -> None:
    # visitor -> upstream proxy (198.51.100.4) -> local proxy (127.0.0.1) -> app
    chain = xff("192.0.2.1, 192.0.2.77, 198.51.100.4")
    assert client_address("127.0.0.1", chain, BEHIND_TWO) == "192.0.2.77"
    # Without the upstream range trusted, the upstream proxy is the client.
    assert client_address("127.0.0.1", chain, LOCAL) == "198.51.100.4"
    # Everything trusted: the left-most entry.
    assert client_address("127.0.0.1", xff("198.51.100.8, 198.51.100.4"), BEHIND_TWO) == (
        "198.51.100.8"
    )


def test_real_ip_is_used_from_a_trusted_peer_without_xff() -> None:
    assert client_address("127.0.0.1", {"x-real-ip": "192.0.2.33"}, LOCAL) == "192.0.2.33"
    both = {"x-real-ip": "192.0.2.33", **xff("192.0.2.44")}
    assert client_address("127.0.0.1", both, LOCAL) == "192.0.2.44"
    assert client_address("127.0.0.1", {"x-real-ip": "nonsense"}, LOCAL) == "127.0.0.1"


def test_garbage_ports_and_mapped_addresses() -> None:
    assert client_address("127.0.0.1", xff("192.0.2.5:4711"), LOCAL) == "192.0.2.5"
    assert client_address("127.0.0.1", xff("[2001:db8::9]:80"), LOCAL) == "2001:db8::9"
    assert client_address("::ffff:127.0.0.1", xff("192.0.2.6"), LOCAL) == "192.0.2.6"
    assert client_address("127.0.0.1", xff("not-an-address"), LOCAL) == "127.0.0.1"
    assert client_address(None, xff("192.0.2.6"), LOCAL) == ""


def test_bad_ranges_are_refused() -> None:
    with pytest.raises(ValueError):
        parse_networks(["not a range"])
    with pytest.raises(ValueError):
        parse_networks([5])


def test_internal_addresses() -> None:
    for address in ("127.0.0.1", "::1", "10.1.2.3", "192.168.1.5", "100.64.0.9", "fd00::1", ""):
        assert is_internal(address), address
    for address in ("192.0.2.1", "198.51.100.1", "2001:db8::1"):
        assert not is_internal(address), address


@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "iPhone · Safari",
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0",
            "Windows · Firefox",
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0 Safari/537.36 Edg/120.0",
            "Windows · Edge",
        ),
        (
            "Mozilla/5.0 (Linux; Android 14; Pixel) AppleWebKit/537.36 Chrome/120.0 Mobile "
            "Safari/537.36",
            "Android · Chrome",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/17 "
            "Safari/605.1.15",
            "Mac · Safari",
        ),
        ("curl/8.0", ""),
        (None, ""),
    ],
)
def test_device_and_browser_in_plain_words(agent, expected) -> None:
    assert describe_agent(agent) == expected


def test_source_line_for_mails() -> None:
    firefox = "Mozilla/5.0 (Windows NT 10.0; rv:1.0) Gecko/1 Firefox/120.0"
    assert describe_source("192.0.2.5", firefox) == "192.0.2.5 (Windows · Firefox)"
    assert describe_source("192.0.2.5", None) == "192.0.2.5"
    assert describe_source("127.0.0.1", None) == "via your server's proxy (address unknown)"
    assert describe_source("10.0.0.2", firefox, "nl") == (
        "via de proxy van je server (adres onbekend) (Windows · Firefox)"
    )


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("192.0.2.10", "192.0.2.10"),
        ("2001:db8:0:1::5", "2001:db8:0:1::/64"),
        ("2001:db8:0:1:ffff::5", "2001:db8:0:1::/64"),
        ("::ffff:192.0.2.10", "192.0.2.10"),
        ("testclient", "testclient"),
        ("", ""),
    ],
)
def test_limits_count_ipv6_per_network_and_ipv4_per_address(address: str, key: str) -> None:
    assert count_key(address) == key
