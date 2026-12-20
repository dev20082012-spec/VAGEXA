# Supabase database and Bravo sign-in

The web application keeps its cookie session. Bravo Studio uses the same
accounts with a bearer token. Supabase is used only as hosted PostgreSQL.
The application does not embed a Supabase key in the browser.

## Database

Set `VAGEXA_DATABASE_URL` to the Supabase connection string. `postgres://` and
`postgresql://` are rewritten to the psycopg driver. A `supabase.co` host
gets `sslmode=require` when that parameter is missing.

Use the direct connection, port 5432, when running migrations. The pooler on
port 6543 is acceptable for the running API; prepared statements are turned
off for that host. Do not commit the password.

On Fly, set the secret and redeploy. When the variable is present, the image
does not start the bundled PostgreSQL.

```powershell
flyctl secrets set --app vagexa-rj-demo VAGEXA_DATABASE_URL="postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres"
flyctl deploy --ha=false --app vagexa-rj-demo
```

Until that secret exists, the public machine keeps the database on its volume.

## Bravo Studio custom authentication

Collection authentication method: Bearer. Leave the token value empty in the
collection settings. Bravo fills it after login.

Login request: `POST https://vagexa-rj-demo.fly.dev/api/v1/auth/login`

```json
{"email": "${email}", "password": "${password}"}
```

In Received Data, select the token field and name it `accessToken`.

User info request: `GET https://vagexa-rj-demo.fly.dev/api/v1/auth/user`

The response contains `id`, `name`, and `email`. Send
`Authorization: Bearer ${accessToken}`.

The investigator account is the same username and password used on the website.
Do not put that password in the Bravo project file if the project is shared.
