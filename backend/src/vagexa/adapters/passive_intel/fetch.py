"""HTTPS GET with a host allow-list, size cap, and private-address refusal."""

from __future__ import annotations

import ipaddress
import json
import socket
import ssl
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from vagexa.api.errors import Problem

MAX_BYTES = 1_000_000
TIMEOUT_SECONDS = 8
ALLOWED_HOSTS = frozenset(
    {
        "cloudflare-dns.com",
        "rdap.org",
        "crt.sh",
        "stat.ripe.net",
    }
)


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        _assert_public_https(newurl, allow_any_public_host=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _assert_public_https(url: str, *, allow_any_public_host: bool) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise Problem(422, "lookup-refused", "Lookup refused", "Lookups use HTTPS to a public host.")
    host = parsed.hostname.lower()
    if not allow_any_public_host and host not in ALLOWED_HOSTS:
        raise Problem(422, "lookup-refused", "Lookup refused", "That lookup host is not allowed.")
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise Problem(
            502, "lookup-failed", "Lookup failed", "The lookup host could not be resolved."
        ) from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            raise Problem(
                422,
                "lookup-refused",
                "Lookup refused",
                "The lookup host resolved to a private address.",
            )


def fetch_json(url: str, *, accept: str = "application/json") -> Any:
    _assert_public_https(url, allow_any_public_host=False)
    request = Request(url, headers={"Accept": accept, "User-Agent": "VAGEXA-passive-intel/1"})
    opener = build_opener(_SafeRedirect, HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read(MAX_BYTES + 1)
    except HTTPError as exc:
        raise Problem(502, "lookup-failed", "Lookup failed", "The public source returned an error.") from exc
    except URLError as exc:
        raise Problem(
            502, "lookup-failed", "Lookup failed", "The public source could not be reached."
        ) from exc
    if len(payload) > MAX_BYTES:
        raise Problem(502, "lookup-failed", "Lookup failed", "The public source response was too large.")
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Problem(
            502, "lookup-failed", "Lookup failed", "The public source did not return JSON."
        ) from exc
