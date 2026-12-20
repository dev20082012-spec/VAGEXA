import { useState } from "react";
import { api, errorText } from "../api/client";
import type { AuditEventRow } from "../api/types";
import { formatDateTime } from "../format";
import { Empty, ErrorBox, Panel, Skeleton, useLoad } from "../ui";
import { useWorkspace } from "./context";

export function AuditTab() {
  const { caseId } = useWorkspace();
  const events = useLoad(
    () => api.auditEvents(caseId),
    [caseId],
    "The audit trail could not be loaded.",
  );
  const [more, setMore] = useState<AuditEventRow[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rows = [...(events.data?.items ?? []), ...more];
  const next = cursor ?? events.data?.next_cursor ?? null;

  async function loadMore() {
    if (!next) return;
    setPending(true);
    setError(null);
    try {
      const body = await api.auditEvents(caseId, next);
      setMore((current) => [...current, ...body.items]);
      setCursor(body.next_cursor);
    } catch (err) {
      setError(errorText(err, "The next audit page could not be loaded."));
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel
      title="Audit trail"
      subtitle="Actions on this investigation. Complaint text is not stored here."
    >
      {events.loading ? <Skeleton lines={6} /> : null}
      {events.error ? <ErrorBox message={events.error} onRetry={events.reload} /> : null}
      {error ? <ErrorBox message={error} /> : null}
      {events.data && rows.length === 0 ? <Empty>No audit event is stored.</Empty> : null}
      {rows.length > 0 ? (
        <table className="table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Object</th>
              <th>Outcome</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item, index) => (
              <tr key={`${item.occurred_at}-${item.action}-${index}`}>
                <td className="mono small">{formatDateTime(item.occurred_at)}</td>
                <td>{item.action}</td>
                <td className="small">{item.object_kind}</td>
                <td>{item.outcome}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {next ? (
        <button className="quiet" type="button" onClick={() => void loadMore()} disabled={pending}>
          {pending ? "Loading…" : "Load more"}
        </button>
      ) : null}
    </Panel>
  );
}
