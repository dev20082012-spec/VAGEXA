import { FormEvent, useState } from "react";
import { api, errorText } from "../api/client";
import type { CopilotAnswer } from "../api/types";
import { formatDateTime } from "../format";
import { AssertionBadge, Empty, ErrorBox, Panel, Skeleton, useLoad } from "../ui";
import { useWorkspace } from "./context";

const TOOLS = [
  { id: "summarize_case", label: "What is loaded on this case?" },
  { id: "trace_summary", label: "Where did the seeded value go?" },
  { id: "list_indicators", label: "Which rules fired?" },
  { id: "common_beneficiaries", label: "Which accounts appear on more than one statement?" },
  { id: "infrastructure_for_case", label: "Which domains and addresses are recorded?" },
  { id: "list_evidence", label: "Which evidence records are stored?" },
];

export function CopilotTab() {
  const { caseId } = useWorkspace();
  const history = useLoad(
    () => api.copilotHistory(caseId),
    [caseId],
    "Copilot history could not be loaded.",
  );
  const evidence = useLoad(
    () => api.evidenceList(caseId, "?limit=50"),
    [caseId],
    "Evidence identifiers could not be loaded.",
  );
  const [tool, setTool] = useState(TOOLS[0].id);
  const [question, setQuestion] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [answer, setAnswer] = useState<CopilotAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      setAnswer(
        await api.askCopilot(caseId, tool, question, tool === "list_evidence" ? selectedIds : []),
      );
      history.reload();
    } catch (err) {
      setError(errorText(err, "The copilot query failed."));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="stack">
      <Panel
        title="Evidence copilot"
        subtitle="The selected tool runs. The question is stored and does not choose the tool. No model is contacted."
      >
        <form onSubmit={onSubmit}>
          <label className="field">
            Tool
            <select value={tool} onChange={(event) => setTool(event.target.value)}>
              {TOOLS.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Question (optional, stored with the case)
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={3}
              maxLength={2000}
            />
          </label>
          {tool === "list_evidence" ? (
            <fieldset className="field">
              <legend>Evidence identifiers (optional, at most 50)</legend>
              {evidence.loading ? <Skeleton /> : null}
              {(evidence.data?.items ?? []).map((item) => (
                <label key={item.id} className="check">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(item.id)}
                    onChange={() =>
                      setSelectedIds((current) =>
                        current.includes(item.id)
                          ? current.filter((value) => value !== item.id)
                          : current.length >= 50
                            ? current
                            : [...current, item.id],
                      )
                    }
                  />
                  <span className="mono small">
                    {item.kind} {item.id.slice(0, 8)}
                  </span>
                </label>
              ))}
            </fieldset>
          ) : null}
          {error ? <ErrorBox message={error} /> : null}
          <button className="primary" type="submit" disabled={pending}>
            {pending ? "Running…" : "Run tool"}
          </button>
        </form>
      </Panel>
      <Panel title="Answer" subtitle="Each statement cites evidence ids from the tool bundle">
        {!answer ? <Empty>Run a tool to see the stored answer.</Empty> : null}
        {answer ? (
          <div className="stack">
            <p className="muted small">{answer.note}</p>
            {answer.statements.map((item) => (
              <div key={item.text} className="record-card">
                <div className="panel-head">
                  <p>{item.text}</p>
                  <AssertionBadge value={item.assertion_kind} />
                </div>
                <p className="muted small">{item.limitations}</p>
                <p className="mono small">
                  {item.evidence_ids.length
                    ? item.evidence_ids.map((id) => id.slice(0, 8)).join(" · ")
                    : "No evidence id on this statement."}
                </p>
              </div>
            ))}
          </div>
        ) : null}
      </Panel>
      <Panel title="Stored queries" subtitle="The question text is not listed here.">
        {history.loading ? <Skeleton /> : null}
        {history.error ? <ErrorBox message={history.error} onRetry={history.reload} /> : null}
        {history.data && history.data.items.length === 0 ? (
          <Empty>No copilot query is stored.</Empty>
        ) : null}
        <ul className="list-plain">
          {(history.data?.items ?? []).map((item) => (
            <li key={item.id}>
              <span className="mono small">{formatDateTime(item.created_at)}</span>{" "}
              {item.tools.join(", ")}
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}
