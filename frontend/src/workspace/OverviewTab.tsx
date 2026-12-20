import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api/client";
import type { InvestigationSummary } from "../api/types";
import { INDICATOR_LABEL, REL_LABEL, formatAmount, formatDateTime } from "../format";
import { ClassBadge, Empty, ErrorBox, Metric, Panel, Skeleton, StatusBadge, useLoad } from "../ui";
import { residualQuestion } from "../legend";
import { useWorkspace } from "./context";

function narrative(summary: InvestigationSummary): string[] {
  const lines: string[] = [];
  const { counts } = summary;
  lines.push(
    `${counts.statements} statements are loaded, containing ${counts.transactions} transaction rows.`,
  );
  const trace = summary.latest_trace;
  if (trace) {
    const residual = trace.residuals[0];
    lines.push(
      `A ${trace.method_version} trace at horizon ${trace.max_layer ?? "?"} published ${trace.flow_count} allocated hops` +
        (residual
          ? `. ${formatAmount(residual.amount, residual.currency)} remains on ${residual.account_masked} as ${residual.reason}.`
          : "."),
    );
  } else {
    lines.push("No fund-flow trace has been run.");
  }
  for (const item of summary.indicators) {
    lines.push(
      `Rule ${item.code} matched on ${item.account_masked}, citing ${item.support_count} transactions.`,
    );
  }
  lines.push(
    `${counts.dns_observations} DNS observations, ${counts.hosting_observations} hosting notes, and ${counts.gateway_records} payment-gateway records are stored.`,
  );
  for (const item of summary.key_relationships.filter(
    (row) => row.rel_type === "gateway_merchant",
  )) {
    lines.push(
      `A gateway record links ${item.from_label} to ${item.to_label}. Classification ${item.classification}, review status ${item.status}.`,
    );
  }
  return lines;
}

function openQuestions(summary: InvestigationSummary): string[] {
  const questions: string[] = [];
  for (const residual of summary.latest_trace?.residuals ?? []) {
    const question = residualQuestion(residual.reason, residual.account_masked ?? "****");
    if (question) questions.push(question);
  }
  const proposed = summary.key_relationships.filter((row) => row.status === "proposed").length;
  if (proposed) {
    questions.push(
      `${proposed} cross-domain or infrastructure relationships await an investigator decision.`,
    );
  }
  if (summary.relationships_by_classification.UNRESOLVED) {
    questions.push(
      "Shared infrastructure is unresolved. Who operates each domain is not established.",
    );
  }
  if (summary.relationships_by_classification.CONTRADICTED) {
    questions.push(
      `${summary.relationships_by_classification.CONTRADICTED} relationships are contradicted. The disagreeing source records are both still stored.`,
    );
  }
  questions.push(
    "Who registered and operates each domain is not established by a stored observation.",
  );
  return questions;
}

export function OverviewTab() {
  const { caseId, summary, summaryError, reloadSummary, canMutate } = useWorkspace();
  const entities = useLoad(() => api.entities(caseId), [caseId], "Entities could not be loaded.");
  const complaints = useLoad(
    () => api.complaints(caseId),
    [caseId],
    "Complaints could not be loaded.",
  );
  const annotations = useLoad(
    () => api.annotations(caseId),
    [caseId],
    "Annotations could not be loaded.",
  );
  const findings = useLoad(() => api.findings(caseId), [caseId], "Findings could not be loaded.");
  const relationships = useLoad(
    () => api.relationships(caseId),
    [caseId],
    "Relationships could not be loaded.",
  );
  const transactions = useLoad(
    () => api.transactions(caseId, "?limit=100"),
    [caseId],
    "Transactions could not be loaded.",
  );
  const [complaintError, setComplaintError] = useState<string | null>(null);
  const [annotationError, setAnnotationError] = useState<string | null>(null);
  const [annotationKind, setAnnotationKind] = useState("complaint");

  if (summaryError) return <ErrorBox message={summaryError} onRetry={reloadSummary} />;
  if (!summary) return <Skeleton lines={6} />;

  const subjects = (entities.data?.accounts ?? [])
    .filter((item) => item.role === "statement_subject")
    .sort((left, right) => right.statement_rows - left.statement_rows);

  const pipeline = [
    {
      label: "Statements",
      value: `${summary.counts.statements} loaded`,
      href: "financial",
    },
    {
      label: "Fund flow",
      value: summary.latest_trace
        ? `${summary.latest_trace.method_version}, ${summary.latest_trace.flow_count} hops`
        : "No trace stored",
      href: "financial?view=flow",
    },
    {
      label: "Rule matches",
      value: `${summary.indicators.length} stored`,
      href: "financial?view=findings",
    },
    {
      label: "Infrastructure",
      value: `${summary.counts.dns_observations + summary.counts.hosting_observations} observations`,
      href: "infrastructure",
    },
    {
      label: "Links",
      value: `${summary.counts.relationships} relationships`,
      href: "unified",
    },
    {
      label: "Report",
      value: "Export from stored results",
      href: "report",
    },
  ];

  return (
    <div className="stack">
      <Panel
        title="Investigation pipeline"
        subtitle="Each stage reads the records already stored on this case. A later stage does not invent a missing source."
      >
        <ol className="pipeline">
          {pipeline.map((step, index) => (
            <li key={step.label}>
              <Link to={`/cases/${caseId}/${step.href}`}>
                <span className="pipeline-index">{index + 1}</span>
                <strong>{step.label}</strong>
                <span className="muted small">{step.value}</span>
              </Link>
            </li>
          ))}
        </ol>
      </Panel>
      <div className="metrics">
        <Metric label="Transactions" value={summary.counts.transactions} />
        <Metric label="Statements" value={summary.counts.statements} />
        <Metric
          label="Accounts cited"
          value={entities.data ? entities.data.accounts.length : "…"}
        />
        <Metric label="Domains" value={entities.data ? entities.data.domains.length : "…"} />
        <Metric
          label="IP addresses"
          value={entities.data ? entities.data.ip_addresses.length : "…"}
        />
        <Metric label="Gateway records" value={summary.counts.gateway_records} />
        <Metric label="Findings" value={summary.counts.findings} />
        <Metric label="Relationships" value={summary.counts.relationships} />
      </div>
      <div className="grid-2">
        <Panel
          title="Case narrative"
          subtitle="Assembled from stored records and analytical results"
        >
          <p>
            <strong>Objective.</strong> {summary.case.title}
          </p>
          <ul>
            {narrative(summary).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="notice caution">{summary.limitations}</p>
        </Panel>
        <Panel title="Open questions" subtitle="Derived from what is and is not stored">
          <ul>
            {openQuestions(summary).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </Panel>
      </div>
      <div className="grid-3">
        <Panel
          title="Fund flow"
          actions={<Link to={`/cases/${caseId}/financial?view=flow`}>Open</Link>}
        >
          {summary.latest_trace ? (
            <>
              <p>
                {summary.latest_trace.method_version}, horizon {summary.latest_trace.max_layer},{" "}
                {summary.latest_trace.flow_count} allocated hops.
              </p>
              {summary.latest_trace.residuals.map((item) => (
                <p key={`${item.account_masked}-${item.reason}`} className="small">
                  Residual <span className="mono">{formatAmount(item.amount, item.currency)}</span>{" "}
                  on <span className="mono">{item.account_masked}</span>: {item.reason}. Not an
                  attributed beneficiary.
                </p>
              ))}
            </>
          ) : (
            <Empty>No trace has been run.</Empty>
          )}
        </Panel>
        <Panel
          title="Transaction patterns"
          actions={<Link to={`/cases/${caseId}/financial?view=findings`}>Open</Link>}
        >
          {summary.indicators.length === 0 ? (
            <Empty>No rule matched in the latest run.</Empty>
          ) : null}
          <ul className="list-plain">
            {summary.indicators.map((item) => (
              <li key={`${item.code}-${item.account_masked}`}>
                <strong>{INDICATOR_LABEL[item.code] ?? item.code}</strong>
                <div className="small muted">
                  <span className="mono">{item.account_masked}</span> · {item.support_count}{" "}
                  supporting rows · rule match
                </div>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel
          title="Cross-domain links"
          actions={<Link to={`/cases/${caseId}/unified`}>Open</Link>}
        >
          {summary.key_relationships.length === 0 ? (
            <Empty>No relationship has been proposed.</Empty>
          ) : null}
          <ul className="list-plain">
            {summary.key_relationships.map((item) => (
              <li key={item.id}>
                <Link to={`/cases/${caseId}/unified?rel=${item.id}`}>
                  {REL_LABEL[item.rel_type] ?? item.rel_type}
                </Link>
                <div className="small">
                  <span className="mono">{item.from_label}</span> →{" "}
                  <span className="mono">{item.to_label}</span>{" "}
                  <ClassBadge value={item.classification} /> <StatusBadge value={item.status} />
                </div>
              </li>
            ))}
          </ul>
        </Panel>
      </div>
      <Panel
        title="Complaints"
        subtitle="Narrative stays on this case. It is not written to application logs."
      >
        {complaints.error ? (
          <ErrorBox message={complaints.error} onRetry={complaints.reload} />
        ) : null}
        {complaints.loading ? <Skeleton /> : null}
        {complaints.data && complaints.data.items.length === 0 ? (
          <Empty>No complaint is stored.</Empty>
        ) : null}
        <ul className="list-plain">
          {(complaints.data?.items ?? []).map((item) => (
            <li key={item.id}>
              <strong className="mono">{item.external_reference}</strong>
              <div className="muted small mono">{item.id}</div>
              <div className="small">{item.narrative}</div>
              {item.amount && item.currency ? (
                <div className="muted small">
                  Reported amount {item.amount} {item.currency}. This is not a confirmed seed.
                </div>
              ) : null}
            </li>
          ))}
        </ul>
        {canMutate ? (
          <form
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const formEl = event.currentTarget;
              const form = new FormData(formEl);
              const reported = String(form.get("reported_at") || "");
              const amount = String(form.get("amount") || "").trim();
              const currency = String(form.get("currency") || "").trim();
              setComplaintError(null);
              void api
                .addComplaint(caseId, {
                  external_reference: String(form.get("external_reference")),
                  narrative: String(form.get("narrative")),
                  reported_at: reported ? new Date(reported).toISOString() : undefined,
                  amount: amount || undefined,
                  currency: currency || undefined,
                })
                .then(() => {
                  complaints.reload();
                  formEl.reset();
                })
                .catch((err: unknown) => {
                  setComplaintError(errorText(err, "The complaint could not be stored."));
                });
            }}
          >
            <label className="field">
              External reference
              <input name="external_reference" required maxLength={64} />
            </label>
            <label className="field">
              Reported at (optional)
              <input name="reported_at" type="datetime-local" />
            </label>
            <div className="grid-2">
              <label className="field">
                Reported amount (optional)
                <input name="amount" inputMode="decimal" />
              </label>
              <label className="field">
                Currency
                <input name="currency" maxLength={3} placeholder="INR" />
              </label>
            </div>
            <label className="field">
              Narrative
              <textarea name="narrative" required maxLength={8000} rows={4} />
            </label>
            {complaintError ? <ErrorBox message={complaintError} /> : null}
            <button className="primary" type="submit">
              Store complaint
            </button>
          </form>
        ) : null}
      </Panel>
      <Panel
        title="Annotations"
        subtitle="Investigator notes. They are stored as text, not as findings."
      >
        {annotations.error ? (
          <ErrorBox message={annotations.error} onRetry={annotations.reload} />
        ) : null}
        {annotations.loading ? <Skeleton /> : null}
        {annotations.data && annotations.data.items.length === 0 ? (
          <Empty>No annotation is stored.</Empty>
        ) : null}
        <ul className="list-plain">
          {(annotations.data?.items ?? []).map((item) => (
            <li key={item.id}>
              <span className="mono small">
                {item.target_kind} {item.target_id.slice(0, 8)}
              </span>
              <div className="small">{item.body}</div>
            </li>
          ))}
        </ul>
        {canMutate ? (
          <form
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const formEl = event.currentTarget;
              const form = new FormData(formEl);
              setAnnotationError(null);
              void api
                .addAnnotation(caseId, {
                  target_kind: String(form.get("target_kind")),
                  target_id: String(form.get("target_id")),
                  body: String(form.get("body")),
                })
                .then(() => {
                  annotations.reload();
                  formEl.reset();
                  setAnnotationKind("complaint");
                })
                .catch((err: unknown) => {
                  setAnnotationError(errorText(err, "The annotation could not be stored."));
                });
            }}
          >
            <label className="field">
              Target
              <select
                name="target_kind"
                value={annotationKind}
                onChange={(event) => setAnnotationKind(event.target.value)}
              >
                <option value="complaint">complaint</option>
                <option value="account">account</option>
                <option value="transaction">transaction</option>
                <option value="finding">finding</option>
                <option value="domain">domain</option>
                <option value="relationship">relationship</option>
              </select>
            </label>
            <label className="field">
              Target record
              <select name="target_id" required>
                <option value="">Choose a record on this case</option>
                {annotationKind === "complaint"
                  ? (complaints.data?.items ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.external_reference}
                      </option>
                    ))
                  : null}
                {annotationKind === "account"
                  ? (entities.data?.accounts ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.masked}
                      </option>
                    ))
                  : null}
                {annotationKind === "transaction"
                  ? (transactions.data?.items ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.booking_date} {item.direction} {item.amount}
                      </option>
                    ))
                  : null}
                {annotationKind === "finding"
                  ? (findings.data?.items ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.finding_kind}: {item.summary.slice(0, 80)}
                      </option>
                    ))
                  : null}
                {annotationKind === "domain"
                  ? (entities.data?.domains ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))
                  : null}
                {annotationKind === "relationship"
                  ? (relationships.data?.items ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.rel_type} {item.from_label} to {item.to_label}
                      </option>
                    ))
                  : null}
              </select>
            </label>
            <label className="field">
              Note
              <textarea name="body" required maxLength={2000} rows={3} />
            </label>
            {annotationError ? <ErrorBox message={annotationError} /> : null}
            <button className="primary" type="submit">
              Store annotation
            </button>
          </form>
        ) : null}
      </Panel>
      <div className="grid-2">
        <Panel title="Key entities" subtitle={entities.data?.note}>
          {entities.error ? <ErrorBox message={entities.error} onRetry={entities.reload} /> : null}
          {entities.loading ? <Skeleton /> : null}
          {entities.data ? (
            <div className="grid-2">
              <div>
                <h3>Statement accounts</h3>
                <ul className="list-plain small">
                  {subjects.slice(0, 8).map((item) => (
                    <li key={item.id} className="mono">
                      {item.masked} · {item.statement_rows} rows
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3>Infrastructure</h3>
                <ul className="list-plain small">
                  {entities.data.domains.map((item) => (
                    <li key={item.id} className="mono">
                      {item.name} · {item.dns_observations} DNS
                      {item.in_gateway_record ? " · in gateway record" : ""}
                    </li>
                  ))}
                  {entities.data.ip_addresses.map((item) => (
                    <li key={item.id} className="mono">
                      {item.address}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}
        </Panel>
        <Panel title="Recent activity" subtitle="Audit actions on this case">
          {summary.recent_activity.length === 0 ? <Empty>No activity recorded.</Empty> : null}
          <table className="table">
            <tbody>
              {summary.recent_activity.map((item, index) => (
                <tr key={`${item.occurred_at}-${item.action}-${index}`}>
                  <td className="mono small">{formatDateTime(item.occurred_at)}</td>
                  <td>{item.action}</td>
                  <td>{item.outcome}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>
    </div>
  );
}
