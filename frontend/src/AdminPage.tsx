import { FormEvent, useState } from "react";
import { api, errorText } from "./api/client";
import { Empty, ErrorBox, Panel, Skeleton, useLoad } from "./ui";

export function AdminPage() {
  const users = useLoad(() => api.users(), [], "Users could not be loaded.");
  const cases = useLoad(() => api.cases(), [], "Investigations could not be loaded.");
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    setMessage(null);
    try {
      await api.createUser({
        username: String(form.get("username")),
        display_name: String(form.get("display_name")),
        password: String(form.get("password")),
        roles: [String(form.get("role"))],
      });
      users.reload();
      setMessage("User created.");
      event.currentTarget.reset();
    } catch (err) {
      setError(errorText(err, "The user could not be created."));
    }
  }

  async function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    setMessage(null);
    try {
      await api.assignCase(
        String(form.get("case_id")),
        String(form.get("user_id")),
        String(form.get("case_role")),
      );
      setMessage("Assignment stored. An administrator still cannot open the case unless assigned.");
    } catch (err) {
      setError(errorText(err, "The assignment could not be stored."));
    }
  }

  return (
    <div className="stack">
      <div>
        <h1>Administration</h1>
        <p className="lede">
          Create users and assign them to investigations. Case content stays hidden until the
          administrator is assigned.
        </p>
      </div>
      {error ? <ErrorBox message={error} /> : null}
      {message ? <p className="notice">{message}</p> : null}
      <Panel title="Users">
        {users.loading ? <Skeleton /> : null}
        {users.error ? <ErrorBox message={users.error} onRetry={users.reload} /> : null}
        {users.data && users.data.items.length === 0 ? <Empty>No users.</Empty> : null}
        <table className="table">
          <thead>
            <tr>
              <th>Username</th>
              <th>Name</th>
              <th>Roles</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {(users.data?.items ?? []).map((item) => (
              <tr key={item.id}>
                <td className="mono">{item.username}</td>
                <td>{item.display_name}</td>
                <td>{item.roles.join(", ")}</td>
                <td>{item.status}</td>
                <td>
                  <button
                    className="quiet"
                    type="button"
                    onClick={() => {
                      setError(null);
                      setMessage(null);
                      void api
                        .setUserStatus(item.id, item.status === "disabled" ? "active" : "disabled")
                        .then(() => {
                          users.reload();
                          setMessage(
                            item.status === "disabled" ? "Account enabled." : "Account disabled.",
                          );
                        })
                        .catch((err: unknown) => {
                          setError(errorText(err, "The account status could not be changed."));
                        });
                    }}
                  >
                    {item.status === "disabled" ? "Enable" : "Disable"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <div className="grid-2">
        <Panel title="Create a user">
          <form onSubmit={createUser}>
            <label className="field">
              Username
              <input name="username" required minLength={3} />
            </label>
            <label className="field">
              Display name
              <input name="display_name" required />
            </label>
            <label className="field">
              Password
              <input name="password" type="password" required minLength={8} />
            </label>
            <label className="field">
              Role
              <select name="role" defaultValue="investigator">
                <option value="investigator">investigator</option>
                <option value="analyst">analyst</option>
                <option value="auditor">auditor</option>
                <option value="administrator">administrator</option>
              </select>
            </label>
            <button className="primary" type="submit">
              Create user
            </button>
          </form>
        </Panel>
        <Panel title="Assign a user to an investigation">
          <form onSubmit={assign}>
            <label className="field">
              Investigation id
              <input
                name="case_id"
                required
                pattern="[0-9a-fA-F-]{36}"
                placeholder="Case UUID from the investigator"
                list="assigned-cases"
              />
              <datalist id="assigned-cases">
                {(cases.data?.items ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.reference}
                  </option>
                ))}
              </datalist>
            </label>
            <p className="muted small">
              An administrator who is not assigned cannot open the case. Paste the investigation id
              supplied by the investigator.
            </p>
            <label className="field">
              User
              <select name="user_id" required>
                {(users.data?.items ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.username}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Case role
              <select name="case_role" defaultValue="investigator">
                <option value="lead">lead</option>
                <option value="investigator">investigator</option>
                <option value="analyst">analyst</option>
                <option value="auditor">auditor</option>
              </select>
            </label>
            <button className="primary" type="submit">
              Assign
            </button>
          </form>
        </Panel>
      </div>
    </div>
  );
}
