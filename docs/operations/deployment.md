# Production deployment and configuration

Docker Compose on a single Linux host is the only supported production
deployment. It runs Web, Scheduler, Handset, and PostgreSQL; Print Worker is
optional. Web (default port 5002) and Handset (8081) bind to host loopback only.
Scheduler and PostgreSQL remain on the internal Compose network. Per-service
Python, systemd, and separately built container installations are not maintained.

## Fresh installation

1. Install a supported Docker Engine and Compose v2.
2. Extract a verified release or check out its tag. Copy `.env.example` to `.env`, restrict it to mode 0600, set a named `WT_ADMIN_EMAIL`, and configure the public origin and proxy settings below. Use a dedicated non-root deployment account with Docker access.
3. Run `./warehouse-together install --generate-secrets`.
4. Configure an HTTPS reverse proxy before signing in remotely. Set `WEB_BASE_URL=https://wms.example.com`, `HANDSET_ALLOWED_ORIGINS=https://wms.example.com`, and `PROXY_HOPS=1` for one trusted proxy, then recreate the application containers to apply the settings.
5. Open the HTTPS URL and sign in using the credentials in the protected file. The initial administrator must change their password. Delete `WT_ADMIN_PASSWORD` from `.env` after changing it.
6. Run `./warehouse-together backup` and `./warehouse-together doctor`. Review [the site acceptance checklist](production-readiness.md).

The command validates configuration, starts local PostgreSQL when selected, builds a release image, waits for PostgreSQL, refuses unknown populated databases, applies the single Alembic head, synchronises all three catalogs, provisions the first administrator, starts services, and waits for health checks.

## HTTPS reverse proxy

[deployment/nginx.conf.example](../../deployment/nginx.conf.example) routes HTTPS
requests to Web and `/socket.io/` to Handset on the same origin. Replace its
example hostname and certificate paths with your own before installing it in
your host's Nginx configuration. The certificate must already exist.

The proxy must overwrite forwarded client-IP and scheme headers. `PROXY_HOPS`
is the exact number of trusted proxy hops; leave it at zero for direct local
development. Do not expose the backends when trusting forwarded headers. For a
containerized proxy, join the private Compose network and use `web:5002` and
`handset:8081` as upstreams instead of publishing the backend ports.

Allow public access only to the proxy's ports 80/443. From another machine,
verify that ports 5002 and 8081 are unreachable, HTTPS login works, and handset
WebSocket connections succeed. A firewall alone should not replace the loopback
binding, since Docker can install its own forwarding rules.

## Configuration

`.env.example` is the configuration reference. `.env` must be mode 0600 and backed up separately in a secrets manager; database dumps intentionally do not contain it.

- `WT_DATABASE_MODE=local` and `COMPOSE_PROFILES=database` use bundled PostgreSQL.
- For external PostgreSQL, set `WT_DATABASE_MODE=external`, remove `database` from `COMPOSE_PROFILES`, and set `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`, and `DATABASE_PASSWORD`. The database and user must already exist and the user must be able to create the `wms` and `engine` schemas.
- `WEB_BASE_URL` is the public HTTPS URL.
- Generated external links use its canonical host. Unknown `Host` values are
  rejected; add intentional aliases to `WEB_TRUSTED_HOSTS` as comma-separated
  hostnames. `WAREHOUSE_BASE_URL` identifies the trusted internal application
  origin and is set by Compose. Health checks accept loopback.
- `HANDSET_ALLOWED_ORIGINS` is a comma-separated allowlist of public browser origins.
- Web session and remember-me cookies are `HttpOnly` and `SameSite=Lax`. They
  become `Secure` automatically when `WEB_BASE_URL` uses HTTPS. Unusual
  cross-site proxy deployments can override `SESSION_COOKIE_SECURE`,
  `SESSION_COOKIE_SAMESITE`, and `REMEMBER_COOKIE_SAMESITE` explicitly.
- Login POSTs are limited per account and per source IP. The old
  `LOGIN_RATE_LIMIT_GLOBAL` setting is accepted as a fallback for the source
  limit; it no longer creates a budget shared by all users. The default in-memory
  backend applies limits independently in each web worker; deployments with
  multiple application hosts should set `RATELIMIT_STORAGE_URI` to a shared
  Flask-Limiter backend.
- Set `COMPOSE_PROFILES=database,printing` to run the optional Print Worker, and point `PRINT_WORKER_CONFIG` at its credential-bearing configuration.
- Keep custom secret files outside the build context. The standard local worker
  configs and `.env` variants are excluded from images; mount credentials at
  runtime. Password changes revoke other browser sessions, remembered logins,
  and handset bearer tokens. The browser that verifies the current password
  remains signed in with fresh credentials.

## Development

Development may run services directly using Python 3.11 and Node 20, but that
is not a supported production topology. Install dependencies from the root
files and run Vite separately. The generated `Web/static/neo` tree is a build
output; the production image always rebuilds it with `npm ci`.

## Upgrade

Check out the exact target release, review its changelog, then run:

```bash
./warehouse-together upgrade --dry-run
./warehouse-together upgrade --target-version 1.1.0
```

The target must match `VERSION` in the checkout/image. A PostgreSQL advisory lock prevents concurrent lifecycle work. The command checks connectivity and free space, enables maintenance mode, creates and verifies a backup, migrates the schema, previews catalog changes for conflicts, applies non-conflicting catalogs, records the result, recreates services, and verifies all health endpoints. Re-running a successful upgrade is safe.

Catalog-managed pages and handset processes retain a hash of the last applied source value. A local-only edit is preserved when the source catalog is unchanged. If both the local definition and its source definition changed, the upgrade stops and reports a conflict. A differing definition from an older installation with no catalog baseline is also treated as a conflict; review it, then [choose which to keep](migration-policy.md#when-your-changes-and-ours-conflict) rather than forcing the upgrade.

The wrapper checks the new release before stopping writers. Stop external integrations and drain database clients during the change window. A failed preflight leaves services running. After the stop step, services can remain offline even if a backup fails before migration. Confirm the failure stage in the logs. If no migration ran, restart the previous containers with `docker compose start` and confirm health. For a failed migration, keep maintenance enabled and follow [rollback](backup-and-rollback.md). Remove a stale `.warehouse-together.lock` directory only after checking that no lifecycle operation is in progress.

## Email

Password reset links need a mail server. Sign in as an administrator, open **Admin → Global Settings → Email**, enter the details from the email provider and choose **Send test and save**. Until then the sign-in screen tells users to ask an administrator.

- The server must accept a user name and password over SMTP. Some providers need an app password, or need this turned on. Services made for sending application email also work.
- `WEB_BASE_URL` must be the address users open, because reset links use it.
- The mail password and AI provider keys are encrypted with `SECRET_KEY`. Enter them again after changing that key or restoring onto a server with a different one.
- If a reset email cannot be sent, the Email page shows why.
