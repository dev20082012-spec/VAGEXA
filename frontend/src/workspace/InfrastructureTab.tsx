import { FormEvent, Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api/client";
import type { ObservationList, RelationshipRow, SourceRecord } from "../api/types";
import { REL_LABEL, formatDateTime } from "../format";
import { ClassBadge, Empty, ErrorBox, Panel, Skeleton, useLoad } from "../ui";
import { RecordPanel } from "./RecordPanel";
import { supportedGateway } from "../selection";
import { useWorkspace } from "./context";

const InfraMap = lazy(() => import("./InfraMap").then((module) => ({ default: module.InfraMap })));

type Indicator = { kind: "domain" | "ip"; value: string };

export function InfrastructureTab() {
  const { caseId, reloadSummary, canMutate } = useWorkspace();
  const [params] = useSearchParams();
  const observations = useLoad(
    () => api.observations(caseId),
    [caseId],
    "Observations could not be loaded.",
  );
  const relationships = useLoad(() => api.relationships(caseId), [caseId]);
  const gateway = useLoad(() => api.gatewayRecords(caseId), [caseId]);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("all");
  const [selected, setSelected] = useState<Indicator | null>(null);
  const [open, setOpen] = useState<{ kind: string; id: string } | null>(null);

  const indicators = useMemo<Indicator[]>(() => {
    const body = observations.data;
    if (!body) return [];
    const domains = new Set(body.dns.map((row) => row.domain));
    for (const item of gateway.data?.items ?? []) {
      const name = item.record.merchant_domain;
      if (typeof name === "string") domains.add(name);
    }
    const addresses = new Set([
      ...body.dns.map((row) => row.rdata),
      ...body.hosting.map((row) => row.ip).filter((value): value is string => Boolean(value)),
    ]);
    return [
      ...Array.from(domains)
        .sort()
        .map((value) => ({ kind: "domain" as const, value })),
      ...Array.from(addresses)
        .sort()
        .map((value) => ({ kind: "ip" as const, value })),
    ];
  }, [observations.data, gateway.data]);

  useEffect(() => {
    if (params.get("focus") !== "bridge" || selected || !relationships.data) return;
    const bridge = supportedGateway(relationships.data.items);
    if (bridge?.to_label) setSelected({ kind: "domain", value: bridge.to_label });
  }, [params, relationships.data, selected]);

  const needle = search.trim().toLowerCase();
  const visible = indicators.filter(
    (item) =>
      (kind === "all" || item.kind === kind) &&
      (!needle || item.value.toLowerCase().includes(needle)),
  );
  const selectFromMap = useCallback((nextKind: "domain" | "ip", value: string) => {
    setSelected({ kind: nextKind, value });
    setOpen(null);
  }, []);

  return (
    <div className="stack">
      {observations.data ? <p className="notice caution">{observations.data.limitation}</p> : null}
      {observations.data ? (
        <Suspense fallback={<Skeleton lines={6} />}>
          <InfraMap
            observations={observations.data}
            gateway={gateway.data?.items ?? []}
            onSelect={selectFromMap}
          />
        </Suspense>
      ) : null}
      <div className="split">
        <Panel
          title="Indicator explorer"
          subtitle="Domains and addresses from stored observations and gateway records. Nothing here was looked up live."
        >
          <div className="toolbar">
            <label className="field">
              Search
              <input
                value={search}
                placeholder="syn-a.test or 203.0.113.50"
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>
            <label className="field">
              Type
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                <option value="all">Domains and IP addresses</option>
                <option value="domain">Domains</option>
                <option value="ip">IP addresses</option>
              </select>
            </label>
          </div>
          {observations.loading ? <Skeleton lines={5} /> : null}
          {observations.error ? (
            <ErrorBox message={observations.error} onRetry={observations.reload} />
          ) : null}
          {observations.data && visible.length === 0 ? <Empty>No indicator matches.</Empty> : null}
          {visible.length > 0 ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Indicator</th>
                  <th>Type</th>
                  <th>Observations</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const count =
                    item.kind === "domain"
                      ? observations.data?.dns.filter((row) => row.domain === item.value).length
                      : (observations.data?.dns.filter((row) => row.rdata === item.value).length ??
                          0) +
                        (observations.data?.hosting.filter((row) => row.ip === item.value).length ??
                          0);
                  const active = selected?.kind === item.kind && selected.value === item.value;
                  return (
                    <tr
                      key={`${item.kind}-${item.value}`}
                      className={`clickable ${active ? "selected" : ""}`}
                      onClick={() => {
                        setSelected(item);
                        setOpen(null);
                      }}
                      tabIndex={0}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") setSelected(item);
                      }}
                    >
                      <td className="mono">{item.value}</td>
                      <td>{item.kind === "domain" ? "Domain" : "IP address"}</td>
                      <td>{count}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : null}
          {observations.data ? (
            <p className="muted small" style={{ marginTop: 10 }}>
              Registration notes: {observations.data.registration.length}. Certificate notes:{" "}
              {observations.data.certificates.length}. ASN notes: {observations.data.asn.length}.
              Live DNS, RDAP, certificate, and ASN lookups run only when this deployment enables
              passive intelligence. A stored note is not a finding of ownership.
            </p>
          ) : null}
        </Panel>
        <div className="sticky">
          {!selected || !observations.data ? (
            <Panel title="Indicator detail">
              <Empty>Select a domain or an address.</Empty>
            </Panel>
          ) : (
            <IndicatorDetail
              caseId={caseId}
              item={selected}
              observations={observations.data}
              relationships={relationships.data?.items ?? []}
              gateway={gateway.data?.items ?? []}
              onOpen={setOpen}
              canMutate={canMutate}
              onLookup={() => {
                observations.reload();
                reloadSummary();
              }}
            />
          )}
          {open ? (
            <Panel title="Source record">
              <RecordPanel caseId={caseId} kind={open.kind} objectId={open.id} />
            </Panel>
          ) : null}
        </div>
      </div>
      {canMutate ? (
        <>
          <RecordObservation
            caseId={caseId}
            onStored={() => {
              observations.reload();
              reloadSummary();
            }}
          />
          <RecordGateway
            caseId={caseId}
            onStored={() => {
              gateway.reload();
              observations.reload();
              reloadSummary();
            }}
          />
        </>
      ) : null}
    </div>
  );
}

function IndicatorDetail({
  caseId,
  item,
  observations,
  relationships,
  gateway,
  onOpen,
  canMutate,
  onLookup,
}: {
  caseId: string;
  item: Indicator;
  observations: ObservationList;
  relationships: RelationshipRow[];
  gateway: SourceRecord[];
  canMutate: boolean;
  onOpen: (value: { kind: string; id: string }) => void;
  onLookup: () => void;
}) {
  const linked = relationships.filter(
    (row) => row.from_label === item.value || row.to_label === item.value,
  );
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [lookupNote, setLookupNote] = useState<string | null>(null);

  async function runLookup(kind: "dns" | "rdap" | "certificates" | "asn") {
    setLookupError(null);
    setLookupNote(null);
    try {
      if (kind === "dns") await api.lookupDns(caseId, item.value);
      if (kind === "rdap") await api.lookupRdap(caseId, item.value);
      if (kind === "certificates") await api.lookupCertificates(caseId, item.value);
      if (kind === "asn") await api.lookupAsn(caseId, item.value);
      setLookupNote("Lookup stored.");
      onLookup();
    } catch (err) {
      setLookupError(errorText(err, "The lookup could not be stored."));
    }
  }

  if (item.kind === "domain") {
    const history = observations.dns
      .filter((row) => row.domain === item.value)
      .sort((left, right) => left.observed_at.localeCompare(right.observed_at));
    const records = gateway.filter((row) => row.record.merchant_domain === item.value);
    const answers = new Set(history.map((row) => row.rdata));
    return (
      <Panel title={item.value} subtitle="Domain">
        {canMutate ? (
          <div className="actions" style={{ marginBottom: 10 }}>
            <button className="quiet" type="button" onClick={() => void runLookup("dns")}>
              Look up DNS
            </button>
            <button className="quiet" type="button" onClick={() => void runLookup("rdap")}>
              Look up RDAP
            </button>
            <button className="quiet" type="button" onClick={() => void runLookup("certificates")}>
              Look up certificates
            </button>
          </div>
        ) : null}
        {lookupError ? <ErrorBox message={lookupError} /> : null}
        {lookupNote ? <p className="notice">{lookupNote}</p> : null}
        <h3>DNS observations, oldest first</h3>
        {history.length === 0 ? (
          <p className="muted small">
            No DNS observation is stored. That does not mean it does not resolve.
          </p>
        ) : null}
        <table className="table">
          <tbody>
            {history.map((row) => (
              <tr key={row.id}>
                <td className="mono small">{formatDateTime(row.observed_at)}</td>
                <td>{row.rrtype}</td>
                <td className="mono">{row.rdata}</td>
                <td>
                  <span
                    className={`badge ${row.data_classification === "synthetic" ? "synthetic" : "neutral"}`}
                  >
                    {row.resolver}
                  </span>
                </td>
                <td>
                  <button
                    className="link small"
                    type="button"
                    onClick={() => onOpen({ kind: "dns_observation", id: row.id })}
                  >
                    Source
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {answers.size > 1 ? (
          <p className="small muted">
            {answers.size} different addresses were recorded over time. Each answer is kept.
          </p>
        ) : null}
        <hr className="divider" />
        <h3>Gateway records naming this domain</h3>
        {records.length === 0 ? <p className="muted small">None.</p> : null}
        <ul className="list-plain small">
          {records.map((row) => (
            <li key={row.object_id}>
              <button
                className="link"
                type="button"
                onClick={() => onOpen({ kind: "gateway_record", id: row.object_id })}
              >
                {String(row.record.source_record_id)}
              </button>{" "}
              settlement account{" "}
              <span className="mono">{String(row.record.payee_account_masked)}</span>
            </li>
          ))}
        </ul>
        <h3>Registration notes</h3>
        {observations.registration.filter((row) => row.domain === item.value).length === 0 ? (
          <p className="muted small">None stored. No RDAP query was made.</p>
        ) : null}
        {observations.registration
          .filter((row) => row.domain === item.value)
          .map((row) => (
            <div key={row.id} className="small">
              <p>
                {row.registrant_label} · {row.registrar_label}
              </p>
              <p className="mono">
                Nameservers {row.nameservers}. Registered {row.registered_on}.
              </p>
              <p className="muted">{row.limitation}</p>
              <button
                className="link"
                type="button"
                onClick={() => onOpen({ kind: "registration_observation", id: row.id })}
              >
                Source {row.source_record_id}
              </button>
            </div>
          ))}
        <h3>Certificate notes</h3>
        {observations.certificates.filter((row) => row.domain === item.value).length === 0 ? (
          <p className="muted small">None stored. No certificate log was queried.</p>
        ) : null}
        {observations.certificates
          .filter((row) => row.domain === item.value)
          .map((row) => (
            <div key={row.id} className="small">
              <p>
                {row.issuer_label} · {row.not_before} to {row.not_after}
              </p>
              <p className="mono">{row.fingerprint}</p>
              <p className="muted">{row.limitation}</p>
              <button
                className="link"
                type="button"
                onClick={() => onOpen({ kind: "certificate_observation", id: row.id })}
              >
                Source {row.source_record_id}
              </button>
            </div>
          ))}
        <Related caseId={caseId} rows={linked} />
      </Panel>
    );
  }
  const domains = observations.dns.filter((row) => row.rdata === item.value);
  const hosting = observations.hosting.filter((row) => row.ip === item.value);
  return (
    <Panel title={item.value} subtitle="IP address. An address is not a location or an identity.">
      {canMutate ? (
        <div className="actions" style={{ marginBottom: 10 }}>
          <button className="quiet" type="button" onClick={() => void runLookup("asn")}>
            Look up ASN
          </button>
        </div>
      ) : null}
      {lookupError ? <ErrorBox message={lookupError} /> : null}
      {lookupNote ? <p className="notice">{lookupNote}</p> : null}
      <h3>Domains observed at this address</h3>
      {domains.length === 0 ? <p className="muted small">None.</p> : null}
      <ul className="list-plain small">
        {domains.map((row) => (
          <li key={row.id}>
            <span className="mono">{row.domain}</span> at {formatDateTime(row.observed_at)}{" "}
            <button
              className="link"
              type="button"
              onClick={() => onOpen({ kind: "dns_observation", id: row.id })}
            >
              Source
            </button>
          </li>
        ))}
      </ul>
      <hr className="divider" />
      <h3>ASN notes</h3>
      {observations.asn.filter((row) => row.ip === item.value).length === 0 ? (
        <p className="muted small">None stored. An address is not located.</p>
      ) : null}
      {observations.asn
        .filter((row) => row.ip === item.value)
        .map((row) => (
          <div key={row.id} className="small">
            <p>
              AS{row.asn} {row.name}
            </p>
            <p className="muted">{row.limitation}</p>
            <button
              className="link"
              type="button"
              onClick={() => onOpen({ kind: "asn_observation", id: row.id })}
            >
              Source {row.source_record_id}
            </button>
          </div>
        ))}
      <hr className="divider" />
      <h3>Hosting notes</h3>
      {hosting.length === 0 ? <p className="muted small">None.</p> : null}
      <ul className="list-plain small">
        {hosting.map((row) => (
          <li key={row.id}>
            {row.provider_name ?? "No provider string"} · {row.source_note}{" "}
            <button
              className="link"
              type="button"
              onClick={() => onOpen({ kind: "hosting_observation", id: row.id })}
            >
              Source
            </button>
          </li>
        ))}
      </ul>
      <Related caseId={caseId} rows={linked} />
      <p className="muted small">
        ASN, network owner, and geolocation are not collected in this deployment.
      </p>
    </Panel>
  );
}

function Related({ caseId, rows }: { caseId: string; rows: RelationshipRow[] }) {
  return (
    <>
      <hr className="divider" />
      <h3>Relationships</h3>
      {rows.length === 0 ? <p className="muted small">None proposed.</p> : null}
      <ul className="list-plain small">
        {rows.map((row) => (
          <li key={row.id}>
            <Link to={`/cases/${caseId}/unified?rel=${row.id}`}>
              {REL_LABEL[row.rel_type] ?? row.rel_type}
            </Link>{" "}
            <ClassBadge value={row.classification} />
            <div className="muted">
              {row.from_label} — {row.to_label}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

function RecordObservation({ caseId, onStored }: { caseId: string; onStored: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>, kind: "dns" | "hosting") {
    event.preventDefault();
    const target = event.currentTarget;
    const form = new FormData(target);
    setPending(true);
    setError(null);
    setMessage(null);
    try {
      const observedAt = new Date(String(form.get("observed_at"))).toISOString();
      const body: Record<string, string> =
        kind === "dns"
          ? {
              kind,
              domain: String(form.get("domain") || ""),
              rrtype: String(form.get("rrtype") || "A"),
              rdata: String(form.get("rdata") || ""),
              observed_at: observedAt,
            }
          : {
              kind,
              ip: String(form.get("ip") || ""),
              provider_name: String(form.get("provider_name") || ""),
              source_note: String(form.get("source_note") || ""),
              observed_at: observedAt,
            };
      await api.addObservation(caseId, body);
      target.reset();
      setMessage("Stored. Earlier observations were kept.");
      onStored();
    } catch (err) {
      setError(errorText(err, "The observation was not stored."));
    } finally {
      setPending(false);
    }
  }

  return (
    <details className="panel">
      <summary>
        <strong>Record an observation you already hold</strong>{" "}
        <span className="muted small">Investigator entry. The name is not resolved.</span>
      </summary>
      <div className="grid-2" style={{ marginTop: 12 }}>
        <form onSubmit={(event) => void submit(event, "dns")}>
          <h3>DNS answer</h3>
          <label className="field">
            Domain
            <input name="domain" required />
          </label>
          <label className="field">
            Type
            <select name="rrtype" defaultValue="A">
              <option value="A">A</option>
              <option value="AAAA">AAAA</option>
            </select>
          </label>
          <label className="field">
            Address
            <input name="rdata" required />
          </label>
          <label className="field">
            Observed at
            <input name="observed_at" type="datetime-local" required />
          </label>
          <button className="primary" type="submit" disabled={pending}>
            Store DNS observation
          </button>
        </form>
        <form onSubmit={(event) => void submit(event, "hosting")}>
          <h3>Hosting note</h3>
          <label className="field">
            IP address
            <input name="ip" />
          </label>
          <label className="field">
            Provider or nameserver string
            <input name="provider_name" />
          </label>
          <label className="field">
            Note
            <input name="source_note" required />
          </label>
          <label className="field">
            Observed at
            <input name="observed_at" type="datetime-local" required />
          </label>
          <button className="primary" type="submit" disabled={pending}>
            Store hosting note
          </button>
        </form>
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const target = event.currentTarget;
          const file = (target.elements.namedItem("observation_file") as HTMLInputElement)
            .files?.[0];
          if (!file) return;
          setPending(true);
          setError(null);
          setMessage(null);
          void api
            .importObservations(caseId, file)
            .then((body) => {
              const failed = body.errors.length;
              setMessage(
                `Stored ${body.inserted} observation${body.inserted === 1 ? "" : "s"}. ${failed} row${failed === 1 ? "" : "s"} were not stored.`,
              );
              target.reset();
              onStored();
            })
            .catch((err: unknown) => {
              setError(errorText(err, "The observation file was not stored."));
            })
            .finally(() => setPending(false));
        }}
      >
        <h3>Import observations you already hold</h3>
        <p className="muted small">CSV or JSON. Names are not resolved.</p>
        <label className="field">
          Observation file
          <input
            name="observation_file"
            type="file"
            accept=".csv,.json,text/csv,application/json"
            required
          />
        </label>
        <button className="primary" type="submit" disabled={pending}>
          Import observations
        </button>
      </form>
      {error ? <ErrorBox message={error} /> : null}
      {message ? <p className="notice">{message}</p> : null}
    </details>
  );
}

function RecordGateway({ caseId, onStored }: { caseId: string; onStored: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const target = event.currentTarget;
    const form = new FormData(target);
    setPending(true);
    setError(null);
    setMessage(null);
    try {
      await api.addGatewayRecord(caseId, {
        source_record_id: String(form.get("source_record_id") || ""),
        payment_reference: String(form.get("payment_reference") || ""),
        payer_account: String(form.get("payer_account") || ""),
        payer_ifsc: String(form.get("payer_ifsc") || ""),
        payee_account: String(form.get("payee_account") || ""),
        payee_ifsc: String(form.get("payee_ifsc") || ""),
        merchant_domain: String(form.get("merchant_domain") || ""),
        merchant_label: String(form.get("merchant_label") || ""),
        amount: String(form.get("amount") || ""),
        currency: String(form.get("currency") || "INR"),
        processed_at: new Date(String(form.get("processed_at"))).toISOString(),
      });
      target.reset();
      setMessage("Gateway record stored. Correlation still requires the matching statement row.");
      onStored();
    } catch (err) {
      setError(errorText(err, "The gateway record was not stored."));
    } finally {
      setPending(false);
    }
  }

  return (
    <details className="panel">
      <summary>
        <strong>Record a payment-gateway row you already hold</strong>{" "}
        <span className="muted small">
          A settlement record is not ownership of the merchant domain.
        </span>
      </summary>
      <form onSubmit={(event) => void submit(event)} style={{ marginTop: 12 }}>
        <div className="grid-2">
          <label className="field">
            Source record id
            <input name="source_record_id" required maxLength={64} />
          </label>
          <label className="field">
            Payment reference
            <input name="payment_reference" required maxLength={64} />
          </label>
          <label className="field">
            Payer account
            <input name="payer_account" />
          </label>
          <label className="field">
            Payer IFSC
            <input name="payer_ifsc" />
          </label>
          <label className="field">
            Payee account
            <input name="payee_account" required />
          </label>
          <label className="field">
            Payee IFSC
            <input name="payee_ifsc" required minLength={11} maxLength={11} />
          </label>
          <label className="field">
            Merchant domain
            <input name="merchant_domain" required />
          </label>
          <label className="field">
            Merchant label
            <input name="merchant_label" />
          </label>
          <label className="field">
            Amount
            <input name="amount" required />
          </label>
          <label className="field">
            Currency
            <input name="currency" defaultValue="INR" required maxLength={3} />
          </label>
          <label className="field">
            Processed at
            <input name="processed_at" type="datetime-local" required />
          </label>
        </div>
        {error ? <ErrorBox message={error} /> : null}
        {message ? <p className="notice">{message}</p> : null}
        <button className="primary" type="submit" disabled={pending}>
          Store gateway record
        </button>
      </form>
    </details>
  );
}
