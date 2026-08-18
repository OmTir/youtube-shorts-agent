"""Small network helpers shared by the upload + trending paths.

Why this exists: on some networks the IPv6 route to Google/Pexels goes dead while the rest of
the internet (and plain ``curl`` to google.com) keeps working. httplib2 (google-api-client) and
``urllib`` then block inside ``socket.connect()`` on an AAAA address until the OS timeout fires,
which shows up as YouTube uploads and Google-RSS fetches "hanging" for minutes. Preferring IPv4
addresses avoids the stall while keeping IPv6 as a fallback, so it is safe on IPv6-only hosts too.
"""

from __future__ import annotations

import os
import socket

_patched = False


def prefer_ipv4() -> None:
    """Reorder DNS results so IPv4 addresses are tried before IPv6.

    Idempotent and cheap. Set ``SHORTS_PREFER_IPV4=0`` to opt out (e.g. an IPv6-only network
    where the A records are the broken ones). IPv6 is not removed — only de-prioritised — so a
    host with no IPv4 address still connects over IPv6.
    """
    global _patched
    if _patched or os.environ.get("SHORTS_PREFER_IPV4", "1") == "0":
        return

    _orig_getaddrinfo = socket.getaddrinfo

    def _ipv4_first(host, port, family=0, *args, **kwargs):
        results = _orig_getaddrinfo(host, port, family, *args, **kwargs)
        # Stable sort: IPv4 (AF_INET) first, everything else after, order otherwise preserved.
        results.sort(key=lambda r: 0 if r[0] == socket.AF_INET else 1)
        return results

    socket.getaddrinfo = _ipv4_first
    _patched = True
