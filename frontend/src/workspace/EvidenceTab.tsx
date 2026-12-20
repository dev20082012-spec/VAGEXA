import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import {
  KIND_LABEL,
  REL_LABEL,
  formatAmount,
  formatBooking,
  formatDateTime,
  shortId,
} from "../format";
import { ClassBadge, Empty, ErrorBox, Panel, Skeleton, useLoad } from "../ui";
import { RecordPanel } from "./RecordPanel";
import { supportedGateway } from "../selection";
import { useWorkspace } from "./context";

type Item = { kind: string; id: string; label: string; time: string; classification: string };

async function loadAllTransactions(caseId: string) {
  const items = [];
  let offset = 0;
  for (let page = 0; page < 50; page += 1) {
    const body = await api.transactions(caseId, `?limit=100&offset=${offset}`);
    items.push(...body.items);
    if (!body.next_cursor) break;
    offset = Number(body.next_cursor);
  }
  return { items, next_cursor: null };
}

export function EvidenceTab() {
  const { caseId, canMutate } = useWorkspace();
  const [params] = useSearchParams();
  const transactions = useLoad(
    () => loadAllTransactions(caseId),
    [caseId],
    "Transactions could not be loaded.",
  );
  const observations = useLoad(
    () => api.observations(caseId),
    [caseId],
    "Observations could not be loaded.",
  );
  const gateway = useLoad(
    () => api.gatewayRecords(caseId),
    [caseId],
    "Gateway records could not be loaded.",
  );
  const complaints = useLoad(
    () => api.complaints(caseId),
    [caseId],
    "Complaints could not be loaded.",
  );
  const relationships = useLoad(() => api.relationships(caseId), [caseId]);
  const findings = useLoad(() => api.findings(caseId, "?limit=200"), [caseId]);
  const evidence = useLoad(
    () => api.evidenceList(caseId, "?limit=50"),
    [caseId],
    "Evidence records could not be loaded.",
  );
  const [moreEvidence, setMoreEvidence] = useState<
    {
      id: string;
      kind: string;
      object_id: string;
      content_hash: string;
      supersedes_id: string | null;
    }[]
  >([]);
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionError, setCorrectionError] = useState<string | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<string | null>(null);
  const [evidenceCursor, setEvidenceCursor] = useState<string | null>(null);
  const [kind, setKind] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Item | null>(null);

  const items = useMemo<Item[]>(() => {
    const rows: Item[] = [];
    for (const item of gateway.data?.items ?? []) {
      rows.push({
        kind: "gateway_record",
        id: item.object_id,
        label: `${String(item.record.source_record_id)} · ${String(item.record.merchant_domain)} · settlement ${String(item.record.payee_account_masked)}`,
        time: formatDateTime(item.time.value),
        classification: item.data_classification,
      });
    }
    for (const row of observations.data?.dns ?? []) {
      rows.push({
        kind: "dns_observation",
        id: row.id,
        label: `${row.domain} ${row.rrtype} ${row.rdata} · ${row.resolver}`,
        time: formatDateTime(row.observed_at),
        classification: row.data_classification,
      });
    }
    for (const row of observations.data?.registration ?? []) {
      rows.push({
        kind: "registration_observation",
        id: row.id,
        label: `${row.source_record_id} · ${row.domain} · ${row.registrant_label}`,
        time: formatDateTime(row.observed_at),
        classification: row.data_classification,
      });
    }
    for (const row of observations.data?.certificates ?? []) {
      rows.push({
        kind: "certificate_observation",
        id: row.id,
        label: `${row.source_record_id} · ${row.domain} · ${row.issuer_label}`,
        time: formatDateTime(row.observed_at),
        classification: row.data_classification,
      });
    }
    for (const row of observations.data?.asn ?? []) {
      rows.push({
        kind: "asn_observation",
        id: row.id,
        label: `${row.source_record_id} · ${row.ip} · AS${row.asn}`,
        time: formatDateTime(row.observed_at),
        classification: row.data_classification,
      });
    }
    for (const row of observations.data?.hosting ?? []) {
      rows.push({
        kind: "hosting_observation",
        id: row.id,
        label: `${row.ip ?? "no address"} · ${row.provider_name ?? "no provider"}`,
        time: formatDateTime(row.observed_at),
        classification: row.data_classification,
      });
    }
    for (const row of complaints.data?.items ?? []) {
      rows.push({
        kind: "complaint",
        id: row.id,
        label: row.external_reference,
        time: row.reported_at ? formatDateTime(row.reported_at) : "report time unknown",
        classification: row.data_classification ?? "synthetic",
      });
    }
    for (const row of transactions.data?.items ?? []) {
      rows.push({
        kind: "transaction",
        id: row.id,
        label: `${row.source_transaction_id ?? `line ${row.line_number}`} · ${row.account_masked} ${row.direction} ${formatAmount(row.amount, row.currency)} · ${row.reference_raw ?? "no reference"}`,
        time: formatBooking(row.booking_date, row.booking_time),
        classification: row.data_classification,
      });
    }
    return rows;
  }, [complaints.data, gateway.data, observations.data, transactions.data]);

  useEffect(() => {
    if (params.get("focus") !== "bridge" || selected || !relationships.data) return;
    const bridge = supportedGateway(relationships.data.items);
    const gatewayId = bridge?.support.find(
      (item) => item.object_kind === "gateway_record",
    )?.object_id;
    const record = items.find((item) => item.kind === "gateway_record" && item.id === gatewayId);
    if (record) setSelected(record);
  }, [items, params, relationships.data, selected]);

  const needle = search.trim().toLowerCase();
  const visible = items.filter(
    (item) =>
      (kind === "all" || item.kind === kind) &&
      (!needle || item.label.toLowerCase().includes(needle)),
  );
  const loading =
    transactions.loading || observations.loading || gateway.loading || complaints.loading;
  const error = transactions.error ?? observations.error ?? gateway.error ?? complaints.error;
  const linked = selected
    ? (relationships.data?.items ?? []).filter((row) =>
        row.support.some((item) => item.object_id === selected.id),
      )
    : [];
  const evidenceRows = [...(evidence.data?.items ?? []), ...moreEvidence];
  const supersededIds = new Set(
    evidenceRows.map((row) => row.supersedes_id).filter((value): value is string => Boolean(value)),
  );
  const cited = selected
    ? (findings.data?.items ?? []).filter((row) =>
        row.support_transaction_ids.includes(selected.id),
      )
    : [];

  return (
    <div className="split">
      <Panel
        title="Evidence repository"
        subtitle="Stored source records: statement rows, DNS observations, hosting notes, and gateway records. Analytical results are listed separately and are not evidence."
      >
        <div className="toolbar">
          <label className="field">
            Type
            <select value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="all">All source records</option>
              <option value="transaction">Statement rows</option>
              <option value="dns_observation">DNS observations</option>
              <option value="hosting_observation">Hosting notes</option>
              <option value="gateway_record">Gateway records</option>
              <option value="registration_observation">Registration notes</option>
              <option value="certificate_observation">Certificate notes</option>
              <option value="asn_observation">ASN notes</option>
              <option value="complaint">Complaints</option>
            </select>
          </label>
          <label className="field">
            Search
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Reference, domain, ****0011"
            />
          </label>
          <span className="muted small">{visible.length} records shown</span>
        </div>
        {loading ? <Skeleton lines={6} /> : null}
        {error ? <ErrorBox message={error} /> : null}
        {!loading && visible.length === 0 ? <Empty>No stored record matches.</Empty> : null}
        {visible.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Record</th>
                  <th>Time</th>
                  <th>Class</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => (
                  <tr
                    key={`${item.kind}-${item.id}`}
                    className={`clickable ${selected?.id === item.id ? "selected" : ""}`}
                    onClick={() => setSelected(item)}
                    tabIndex={0}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        setSelected(item);
                      }
                    }}
                  >
                    <td>{KIND_LABEL[item.kind] ?? item.kind}</td>
                    <td className="small">
                      {item.label}
                      <div className="muted mono">id {shortId(item.id)}</div>
                    </td>
                    <td className="small mono">{item.time}</td>
                    <td>
                      <span
                        className={`badge ${item.classification === "synthetic" ? "synthetic" : "neutral"}`}
                      >
                        {item.classification}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>
      <Panel
        title="Evidence records"
        subtitle="Append-only evidence identifiers. These hashes cite stored objects; they are not a second copy of the source."
      >
        {evidence.loading ? <Skeleton /> : null}
        {evidence.error ? <ErrorBox message={evidence.error} onRetry={evidence.reload} /> : null}
        {correctionError ? <ErrorBox message={correctionError} /> : null}
        <ul className="list-plain small">
          {evidenceRows.map((row) => (
            <li key={row.id}>
              <button className="quiet" type="button" onClick={() => setSelectedEvidence(row.id)}>
                <span className="mono">{row.kind}</span> · object {shortId(row.object_id)} · hash{" "}
                <span className="mono">{row.content_hash.slice(0, 12)}</span>
                {row.supersedes_id ? (
                  <span className="muted"> · supersedes {shortId(row.supersedes_id)}</span>
                ) : null}
              </button>
            </li>
          ))}
        </ul>
        {canMutate && selectedEvidence && !supersededIds.has(selectedEvidence) ? (
          <form
            className="stack"
            onSubmit={(event) => {
              event.preventDefault();
              setCorrectionError(null);
              void api
                .supersedeEvidence(caseId, selectedEvidence, correctionReason)
                .then(() => {
                  setCorrectionReason("");
                  setMoreEvidence([]);
                  setEvidenceCursor(null);
                  evidence.reload();
                })
                .catch((error: unknown) => {
                  setCorrectionError(
                    error instanceof Error ? error.message : "The correction could not be stored.",
                  );
                });
            }}
          >
            <label className="field">
              Correction reason
              <input
                value={correctionReason}
                onChange={(event) => setCorrectionReason(event.target.value)}
                maxLength={500}
                required
              />
            </label>
            <button className="quiet" type="submit">
              Record correction
            </button>
          </form>
        ) : null}
        {(evidenceCursor ?? evidence.data?.next_cursor) ? (
          <button
            className="quiet"
            type="button"
            onClick={() => {
              const cursor = evidenceCursor ?? evidence.data?.next_cursor;
              if (!cursor) return;
              void api.evidenceList(caseId, `?limit=50&cursor=${cursor}`).then((body) => {
                setMoreEvidence((rows) => [...rows, ...body.items]);
                setEvidenceCursor(body.next_cursor);
              });
            }}
          >
            Load more evidence records
          </button>
        ) : null}
      </Panel>
      <div className="sticky">
        {!selected ? (
          <Panel title="Evidence detail">
            <Empty>
              Select a record to see its source, provenance, and the analytical results that cite
              it.
            </Empty>
          </Panel>
        ) : (
          <Panel
            title={KIND_LABEL[selected.kind] ?? selected.kind}
            subtitle="As stored. Not edited by any analysis."
          >
            <RecordPanel caseId={caseId} kind={selected.kind} objectId={selected.id} />
            <hr className="divider" />
            <h3>Analytical results citing this record</h3>
            {linked.length === 0 && cited.length === 0 ? (
              <p className="muted small">None.</p>
            ) : null}
            <ul className="list-plain small">
              {linked.map((row) => (
                <li key={row.id}>
                  <Link to={`/cases/${caseId}/unified?rel=${row.id}`}>
                    {REL_LABEL[row.rel_type] ?? row.rel_type}
                  </Link>{" "}
                  <ClassBadge value={row.classification} />{" "}
                  <span className="mono">{row.method_version}</span>
                  <div className="muted">{row.limitation}</div>
                </li>
              ))}
              {cited.map((row) => (
                <li key={row.id}>
                  Finding: {row.finding_kind} · <span className="mono">{row.method_version}</span>
                  <div className="muted">{row.limitations}</div>
                </li>
              ))}
            </ul>
            <p className="muted small">
              VAGEXA does not certify records as forensically or legally admissible.
            </p>
          </Panel>
        )}
      </div>
    </div>
  );
}
