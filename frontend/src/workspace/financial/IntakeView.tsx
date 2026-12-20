import { FormEvent, useState } from "react";
import { api, errorText } from "../../api/client";
import type { IngestionIssue, IngestionJob } from "../../api/types";
import { Empty, ErrorBox, Panel, Skeleton, useLoad } from "../../ui";
import { useWorkspace } from "../context";

async function waitForJob(job: IngestionJob): Promise<IngestionJob> {
  let current = job;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (current.status !== "queued" && current.status !== "running") return current;
    await new Promise((resolve) => {
      window.setTimeout(resolve, 250);
    });
    current = await api.job(current.id);
  }
  return current;
}

export function IntakeView({ caseId, onLoaded }: { caseId: string; onLoaded: () => void }) {
  const { canMutate } = useWorkspace();
  const statements = useLoad(
    () => api.statements(caseId),
    [caseId],
    "Statements could not be loaded.",
  );
  const [job, setJob] = useState<IngestionJob | null>(null);
  const [issues, setIssues] = useState<IngestionIssue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [reprocessError, setReprocessError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("file");
    if (!(file instanceof File) || file.size === 0) {
      setError("Choose a CSV or JSON file.");
      return;
    }
    setPending(true);
    setError(null);
    setJob(null);
    setIssues([]);
    try {
      const created = await waitForJob(
        await api.uploadDataset(
          caseId,
          file,
          String(form.get("subject_account") || ""),
          String(form.get("subject_ifsc") || ""),
          String(form.get("subject_vpa") || ""),
        ),
      );
      setJob(created);
      setIssues((await api.jobIssues(created.id)).items);
      statements.reload();
      onLoaded();
    } catch (err) {
      setError(errorText(err, "The upload failed."));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="split">
      <Panel
        title="Load a statement or transfer file"
        subtitle="CSV or JSON. The same file twice returns the first job and adds no rows. Invalid rows are listed, not dropped."
      >
        {!canMutate ? (
          <p className="muted">This role or a closed investigation cannot load a new file.</p>
        ) : null}
        <form onSubmit={onSubmit}>
          <label className="field">
            File
            <input
              name="file"
              type="file"
              accept=".csv,.json,text/csv,application/json"
              required
              disabled={!canMutate}
            />
          </label>
          <div className="grid-2">
            <label className="field">
              Statement account (statement files only)
              <input name="subject_account" />
            </label>
            <label className="field">
              Statement IFSC
              <input name="subject_ifsc" />
            </label>
          </div>
          <label className="field">
            Statement VPA (instead of account and IFSC)
            <input name="subject_vpa" />
          </label>
          {error ? <ErrorBox message={error} /> : null}
          <button className="primary" type="submit" disabled={pending || !canMutate}>
            {pending ? "Loading…" : "Load file"}
          </button>
        </form>
      </Panel>
      <Panel title="Ingestion result">
        {!job ? <Empty>No file loaded in this session.</Empty> : null}
        {job ? (
          <>
            <p>
              Job <strong>{job.status}</strong>. {job.summary.records_valid} valid,{" "}
              {job.summary.records_invalid} invalid, {job.summary.records_duplicate} duplicate,{" "}
              {job.summary.records_potential_duplicate} similar rows kept separate.
              {job.summary.idempotent_replay
                ? " This file was already loaded, so no rows were added."
                : ""}
            </p>
            {issues.length > 0 ? (
              <table className="table">
                <thead>
                  <tr>
                    <th>Row</th>
                    <th>Field</th>
                    <th>Problem</th>
                    <th>Correction</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((issue) => (
                    <tr key={`${issue.line_number}-${issue.field_name}-${issue.category}`}>
                      <td>{issue.line_number}</td>
                      <td>{issue.field_name}</td>
                      <td>
                        {issue.category}
                        <div className="small muted">{issue.message}</div>
                      </td>
                      <td className="small">{issue.suggestion}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No row was rejected.</p>
            )}
          </>
        ) : null}
      </Panel>
      <Panel
        title="Stored statements"
        subtitle="A reprocess reads the original bytes and inserts a new statement. The earlier rows stay stored and drop out of current queries."
      >
        {statements.error ? (
          <ErrorBox message={statements.error} onRetry={statements.reload} />
        ) : null}
        {statements.loading ? <Skeleton /> : null}
        {reprocessError ? <ErrorBox message={reprocessError} /> : null}
        {statements.data && statements.data.items.length === 0 ? (
          <Empty>No statement is stored.</Empty>
        ) : null}
        {statements.data && statements.data.items.length > 0 ? (
          <table className="table">
            <thead>
              <tr>
                <th>Account</th>
                <th>Parser</th>
                <th>File</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {statements.data.items.map((item) => (
                <tr key={item.id}>
                  <td className="mono">{item.account_masked}</td>
                  <td>
                    {item.parser_name} {item.parser_version}
                  </td>
                  <td className="small">{item.original_filename}</td>
                  <td>
                    <button
                      className="quiet"
                      type="button"
                      onClick={() => {
                        void api
                          .downloadStatementSource(item.id)
                          .then((blob) => {
                            const url = URL.createObjectURL(blob);
                            const link = document.createElement("a");
                            link.href = url;
                            link.download = item.original_filename || "statement.bin";
                            link.click();
                            URL.revokeObjectURL(url);
                          })
                          .catch((err: unknown) => {
                            setReprocessError(
                              errorText(err, "The original file could not be downloaded."),
                            );
                          });
                      }}
                    >
                      Download original
                    </button>
                    {canMutate && item.current ? (
                      <button
                        className="quiet"
                        type="button"
                        onClick={() => {
                          setReprocessError(null);
                          void api
                            .reprocessStatement(item.id)
                            .then(async (queued) => {
                              const created = await waitForJob(queued);
                              setJob(created);
                              setIssues((await api.jobIssues(created.id)).items);
                              statements.reload();
                              onLoaded();
                            })
                            .catch((err: unknown) => {
                              setReprocessError(
                                errorText(err, "The statement could not be reprocessed."),
                              );
                            });
                        }}
                      >
                        Reprocess
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </Panel>
    </div>
  );
}
