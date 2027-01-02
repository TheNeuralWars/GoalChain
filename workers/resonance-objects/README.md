# Resonance Objects Worker

## Database setup and migrations

Wrangler tracks applied files in `d1_migrations`; `wrangler.toml` sets `migrations_dir = "migrations"`.

### New database

Run from `workers/resonance-objects/`:

1. `wrangler d1 migrations apply goalworld-resonance-objects-preview --remote`
   - `0000_initial.sql` creates the original tables.
   - `0001_neutral_provider_column.sql` renames `printful_sync_id` to `provider_sync_id`.
2. `wrangler d1 execute goalworld-resonance-objects-preview --remote --file seed.sql`

Do **not** apply `schema.sql` before running these migrations. `schema.sql` is a consolidated snapshot of the current schema, used by the unit tests.

### Existing database already using `provider_sync_id`

The preview database was originally created from `schema.sql`, and migration 0001 was applied manually.

1. Check that `PRAGMA table_info(candidates);` shows `provider_sync_id` and no `printful_sync_id`.
2. If it still shows the old column, apply `migrations/0001_neutral_provider_column.sql` manually once.
3. Record the initial state: `wrangler d1 execute goalworld-resonance-objects-preview --remote --file baseline-existing.sql`.
4. From then on, use `wrangler d1 migrations apply ...`.

SQLite has no conditional `ALTER TABLE ... RENAME COLUMN`; Wrangler's tracking prevents applying 0001 twice. Add future changes as numbered migrations and update `schema.sql` as well.

## Turnstile

Turnstile is always required for votes and proposals. If its site key or secret is missing, requests fail with HTTP 503.
The only exception is `TURNSTILE_DISABLE_FOR_TESTS = "true"`, used by automated tests. Never set this flag on a deployed Worker.

Turnstile is verified before rate limits, so failed captcha checks do not consume the quota.
Verified requests allow **3 intentos** per network and candidate every 24 hours, 15 vote attempts per network every 10 minutes, and 5 proposals per network per hour. IPv6 addresses are grouped by /64.

## Public visibility

The public candidates endpoint returns only `voting`, `winner_pending_sign`, `approved_nico`, `published_draft` and `published_draft_dryrun`. The director can list every state through the authenticated `GET /api/objects/admin/candidates`. Vote and proposal bodies are limited to 8 KB.

See [DEPLOY-PRODUCTION.md](DEPLOY-PRODUCTION.md) for the production plan.
