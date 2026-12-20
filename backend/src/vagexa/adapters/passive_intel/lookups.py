"""Parse public DNS, RDAP, certificate-transparency, and ASN answers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from vagexa.adapters.passive_intel.fetch import fetch_json
from vagexa.api.errors import Problem
from vagexa.intelligence.digital.normalise import IndicatorRejected, normalise_domain, normalise_ip

JsonFetch = Callable[[str], Any]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def lookup_dns(domain: str, fetch: JsonFetch | None = None) -> list[dict[str, str]]:
    getter = fetch or (lambda url: fetch_json(url, accept="application/dns-json"))
    name = normalise_domain(domain)
    observed = _now()
    rows: list[dict[str, str]] = []
    for rrtype in ("A", "AAAA"):
        url = f"https://cloudflare-dns.com/dns-query?name={quote(name)}&type={rrtype}"
        body = getter(url)
        answers = body.get("Answer") if isinstance(body, dict) else None
        if not isinstance(answers, list):
            continue
        for answer in answers:
            if not isinstance(answer, dict):
                continue
            data = str(answer.get("data", "")).strip()
            try:
                address = normalise_ip(data)
            except IndicatorRejected:
                continue
            rows.append(
                {
                    "domain": name,
                    "rrtype": rrtype,
                    "rdata": address,
                    "observed_at": observed,
                    "resolver": "cloudflare-dns.com",
                }
            )
    return rows


def lookup_rdap(domain: str, fetch: JsonFetch | None = None) -> dict[str, str]:
    getter = fetch or fetch_json
    name = normalise_domain(domain)
    body = getter(f"https://rdap.org/domain/{quote(name)}")
    if not isinstance(body, dict):
        raise Problem(502, "lookup-failed", "Lookup failed", "RDAP did not return an object.")
    registrar = "unknown"
    for entity in body.get("entities") or []:
        if not isinstance(entity, dict):
            continue
        roles = entity.get("roles") or []
        if "registrar" in roles:
            vcard = entity.get("vcardArray")
            registrar = _vcard_fn(vcard) or str(entity.get("handle") or "unknown")
            break
    nameservers = []
    for item in body.get("nameservers") or []:
        if isinstance(item, dict) and item.get("ldhName"):
            nameservers.append(str(item["ldhName"]).rstrip(".").lower())
    registered = "1970-01-01"
    for event in body.get("events") or []:
        if isinstance(event, dict) and event.get("eventAction") == "registration":
            stamp = str(event.get("eventDate") or "")[:10]
            if len(stamp) == 10:
                registered = stamp
            break
    return {
        "domain": name,
        "source_record_id": f"rdap:{name}:{_now()}",
        "registrant_label": "redacted-or-unavailable",
        "registrar_label": registrar[:120] or "unknown",
        "nameservers": ", ".join(nameservers) or "none-listed",
        "registered_on": registered,
        "observed_at": _now(),
        "source_note": "RDAP query via rdap.org. Registrant contact data is not stored.",
    }


def lookup_certificates(domain: str, fetch: JsonFetch | None = None) -> list[dict[str, str]]:
    getter = fetch or fetch_json
    name = normalise_domain(domain)
    body = getter(f"https://crt.sh/?q={quote(name)}&output=json")
    if not isinstance(body, list):
        return []
    observed = _now()
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in body[:20]:
        if not isinstance(item, dict):
            continue
        serial = str(item.get("serial_number") or item.get("id") or "").strip()
        if not serial or serial in seen:
            continue
        seen.add(serial)
        not_before = str(item.get("not_before") or "")[:10]
        not_after = str(item.get("not_after") or "")[:10]
        if len(not_before) != 10 or len(not_after) != 10:
            continue
        rows.append(
            {
                "domain": name,
                "source_record_id": f"ct:{serial}",
                "fingerprint": serial,
                "issuer_label": str(item.get("issuer_name") or "unknown")[:200],
                "subject_label": str(item.get("common_name") or name)[:200],
                "not_before": not_before,
                "not_after": not_after,
                "observed_at": observed,
                "source_note": (
                    "Certificate Transparency query via crt.sh. "
                    "The fingerprint field stores the published serial."
                ),
            }
        )
    return rows


def lookup_asn(ip: str, fetch: JsonFetch | None = None) -> dict[str, str] | None:
    getter = fetch or fetch_json
    address = normalise_ip(ip)
    body = getter(f"https://stat.ripe.net/data/prefix-overview/data.json?resource={quote(address)}")
    data = body.get("data") if isinstance(body, dict) else None
    asns = data.get("asns") if isinstance(data, dict) else None
    if not isinstance(asns, list) or not asns:
        return None
    first = asns[0]
    if not isinstance(first, dict) or first.get("asn") is None:
        return None
    return {
        "ip": address,
        "asn": str(first["asn"]),
        "asn_name": str(first.get("holder") or f"AS{first['asn']}")[:200],
        "source_record_id": f"asn:{address}:{first['asn']}:{_now()}",
        "observed_at": _now(),
        "source_note": "ASN query via RIPEstat. This is a routing observation, not a location.",
    }


def _vcard_fn(vcard: object) -> str | None:
    if not isinstance(vcard, list) or len(vcard) < 2 or not isinstance(vcard[1], list):
        return None
    for item in vcard[1]:
        if isinstance(item, list) and item and item[0] == "fn" and len(item) >= 4:
            return str(item[3])
    return None
