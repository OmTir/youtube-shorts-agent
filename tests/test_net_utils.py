"""prefer_ipv4() reorders DNS results IPv4-first so a dead IPv6 route can't hang uploads/fetches.
It must keep IPv6 as a fallback (never drop it), be idempotent, and honour the opt-out env var.
"""

import socket

import net_utils

_V6 = (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("::1", 443, 0, 0))
_V4 = (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("1.2.3.4", 443))


def _install_fake(monkeypatch, results):
    """Point socket.getaddrinfo at a fake returning `results`, and reset the patch flag."""
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: list(results))
    monkeypatch.setattr(net_utils, "_patched", False)


def test_reorders_ipv4_first(monkeypatch):
    _install_fake(monkeypatch, [_V6, _V4])  # server hands back IPv6 first
    net_utils.prefer_ipv4()
    out = socket.getaddrinfo("example.com", 443)
    assert out[0][0] == socket.AF_INET  # IPv4 now tried first
    assert _V6 in out  # IPv6 preserved as a fallback, not dropped


def test_idempotent(monkeypatch):
    _install_fake(monkeypatch, [_V6, _V4])
    net_utils.prefer_ipv4()
    net_utils.prefer_ipv4()  # second call must not double-wrap or break ordering
    out = socket.getaddrinfo("example.com", 443)
    assert [r[0] for r in out] == [socket.AF_INET, socket.AF_INET6]


def test_opt_out_env(monkeypatch):
    monkeypatch.setenv("SHORTS_PREFER_IPV4", "0")
    _install_fake(monkeypatch, [_V6, _V4])
    net_utils.prefer_ipv4()
    out = socket.getaddrinfo("example.com", 443)
    assert out[0][0] == socket.AF_INET6  # untouched — original order preserved
