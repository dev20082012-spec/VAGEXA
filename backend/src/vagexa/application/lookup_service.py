"""Run passive lookups for investigator-supplied indicators already named on the case."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vagexa.adapters.passive_intel.lookups import lookup_asn, lookup_certificates, lookup_dns, lookup_rdap
from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    AsnObservation,
    AuditEvent,
    CertificateObservation,
    DnsObservation,
    DomainName,
    GatewayRecord,
    HostingObservation,
    IpAddress,
    RegistrationObservation,
)
from vagexa.api.errors import Problem
from vagexa.application import infrastructure_service
from vagexa.application.auth_service import Principal
from vagexa.config import Settings
from vagexa.intelligence.digital.normalise import (
    IndicatorRejected,
    normalise_domain,
    normalise_ip,
    refuse_lookup_target,
)

LIVE = "public_intelligence"
METHOD = "passive_intel.v1"
LOOKUP_LIMIT = 10
LOOKUP_WINDOW = timedelta(minutes=15)


def _require_on(settings: Settings) -> None:
    if not settings.passive_intel:
        raise Problem(
            409,
            "passive-intel-off",
            "Live lookup is off",
            "Enter the observation the investigator already holds. "
            "This deployment does not query public sources.",
        )


def _refuse(target: str) -> None:
    refusal = refuse_lookup_target(target)
    if refusal is not None:
        raise Problem(422, refusal.code, "Lookup refused", refusal.message)


def _rate_limit(db: Session, principal: Principal, case_id: uuid.UUID) -> None:
    since = datetime.now(UTC) - LOOKUP_WINDOW
    count = db.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.actor_id == principal.id,
            AuditEvent.case_id == case_id,
            AuditEvent.action == "passive.lookup",
            AuditEvent.occurred_at >= since,
        )
    )
    if int(count or 0) >= LOOKUP_LIMIT:
        raise Problem(
            429,
            "rate-limited",
            "Lookup limit reached",
            "This case has reached the passive lookup limit for the current window.",
        )


def _domain_on_case(db: Session, case_id: uuid.UUID, domain: str) -> None:
    try:
        name = normalise_domain(domain)
    except IndicatorRejected as exc:
        raise Problem(422, exc.code, "Invalid domain", exc.message) from exc
    row = db.scalar(select(DomainName).where(DomainName.name_norm == name))
    if row is None:
        raise Problem(
            422,
            "indicator-not-on-case",
            "Indicator not on this case",
            "Record the domain on this case before requesting a lookup.",
        )
    cited = (
        db.scalar(
            select(DnsObservation.id).where(
                DnsObservation.case_id == case_id, DnsObservation.domain_id == row.id
            )
        )
        or db.scalar(
            select(RegistrationObservation.id).where(
                RegistrationObservation.case_id == case_id, RegistrationObservation.domain_id == row.id
            )
        )
        or db.scalar(
            select(CertificateObservation.id).where(
                CertificateObservation.case_id == case_id, CertificateObservation.domain_id == row.id
            )
        )
        or db.scalar(
            select(GatewayRecord.id).where(
                GatewayRecord.case_id == case_id, GatewayRecord.merchant_domain_id == row.id
            )
        )
    )
    if cited is None:
        raise Problem(
            422,
            "indicator-not-on-case",
            "Indicator not on this case",
            "Record the domain on this case before requesting a lookup.",
        )


def _ip_on_case(db: Session, case_id: uuid.UUID, ip: str) -> None:
    try:
        address = normalise_ip(ip)
    except IndicatorRejected as exc:
        raise Problem(422, exc.code, "Invalid address", exc.message) from exc
    row = db.scalar(select(IpAddress).where(IpAddress.address == address))
    if row is None:
        raise Problem(
            422,
            "indicator-not-on-case",
            "Indicator not on this case",
            "Record the address on this case before requesting a lookup.",
        )
    cited = (
        db.scalar(
            select(DnsObservation.id).where(
                DnsObservation.case_id == case_id, DnsObservation.ip_address_id == row.id
            )
        )
        or db.scalar(
            select(HostingObservation.id).where(
                HostingObservation.case_id == case_id, HostingObservation.ip_address_id == row.id
            )
        )
        or db.scalar(
            select(AsnObservation.id).where(
                AsnObservation.case_id == case_id, AsnObservation.ip_address_id == row.id
            )
        )
    )
    if cited is None:
        raise Problem(
            422,
            "indicator-not-on-case",
            "Indicator not on this case",
            "Record the address on this case before requesting a lookup.",
        )


def _begin_lookup(
    db: Session,
    principal: Principal,
    case_id: uuid.UUID,
    request_id: str | None,
    target_kind: str,
) -> None:
    infrastructure_service._case(db, principal, case_id, write=True, request_id=request_id)
    _rate_limit(db, principal, case_id)
    append_audit(
        db,
        action="passive.lookup",
        outcome="success",
        object_kind=target_kind,
        actor_id=principal.id,
        case_id=case_id,
        request_id=request_id,
        detail={"method": METHOD},
    )


def lookup_domain_dns(
    db: Session,
    settings: Settings,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    domain: str,
    request_id: str | None,
) -> dict[str, object]:
    infrastructure_service._case(db, principal, case_id, write=True, request_id=request_id)
    _require_on(settings)
    _refuse(domain)
    _begin_lookup(db, principal, case_id, request_id, "domain")
    _domain_on_case(db, case_id, domain)
    answers = lookup_dns(domain)
    stored = []
    for item in answers:
        row = infrastructure_service.add_dns(
            db,
            principal,
            case_id=case_id,
            domain=item["domain"],
            rrtype=item["rrtype"],
            rdata=item["rdata"],
            observed_at=item["observed_at"],
            request_id=request_id,
            resolver=item["resolver"],
            classification=LIVE,
            source_system="cloudflare-dns.com",
            method_name=METHOD,
        )
        stored.append(str(row.id))
    return {"inserted": len(stored), "ids": stored, "observed_at": datetime.now(UTC).isoformat()}


def lookup_domain_rdap(
    db: Session,
    settings: Settings,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    domain: str,
    request_id: str | None,
) -> dict[str, object]:
    infrastructure_service._case(db, principal, case_id, write=True, request_id=request_id)
    _require_on(settings)
    _refuse(domain)
    _begin_lookup(db, principal, case_id, request_id, "domain")
    _domain_on_case(db, case_id, domain)
    item = lookup_rdap(domain)
    row = infrastructure_service.add_registration(
        db,
        principal,
        case_id=case_id,
        request_id=request_id,
        classification=LIVE,
        source_system="rdap.org",
        method_name=METHOD,
        **item,
    )
    return {"id": str(row.id), "domain": item["domain"]}


def lookup_domain_certificates(
    db: Session,
    settings: Settings,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    domain: str,
    request_id: str | None,
) -> dict[str, object]:
    infrastructure_service._case(db, principal, case_id, write=True, request_id=request_id)
    _require_on(settings)
    _refuse(domain)
    _begin_lookup(db, principal, case_id, request_id, "domain")
    _domain_on_case(db, case_id, domain)
    stored = []
    for item in lookup_certificates(domain):
        row = infrastructure_service.add_certificate(
            db,
            principal,
            case_id=case_id,
            request_id=request_id,
            classification=LIVE,
            source_system="crt.sh",
            method_name=METHOD,
            **item,
        )
        stored.append(str(row.id))
    return {"inserted": len(stored), "ids": stored}


def lookup_ip_asn(
    db: Session,
    settings: Settings,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    ip: str,
    request_id: str | None,
) -> dict[str, object]:
    infrastructure_service._case(db, principal, case_id, write=True, request_id=request_id)
    _require_on(settings)
    _refuse(ip)
    _begin_lookup(db, principal, case_id, request_id, "ip")
    _ip_on_case(db, case_id, ip)
    item = lookup_asn(ip)
    if item is None:
        return {"inserted": 0, "reason": "no_asn"}
    row = infrastructure_service.add_asn(
        db,
        principal,
        case_id=case_id,
        request_id=request_id,
        allow_public_asn=True,
        classification=LIVE,
        source_system="stat.ripe.net",
        method_name=METHOD,
        **item,
    )
    return {"id": str(row.id), "asn": item["asn"]}
