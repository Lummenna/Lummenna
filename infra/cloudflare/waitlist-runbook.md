# Waitlist runbook — Cloudflare D1

Operational procedure for the stable-release waitlist. The site's copy promises
one thing: *"one notice when the stable package is published"*. This document is
how that promise is kept, and how an address is removed on request.

The schema is `waitlist_schema.sql`. The handler is `functions/api/waitlist.js`
(tested by `tests/waitlist.test.mjs`, run in CI).

## What the table holds, and why so little

| Column | Written by | Purpose |
|---|---|---|
| `email` | the Function | the address, lower-cased and trimmed so `UNIQUE` de-duplicates |
| `consent` | the Function | `1` only — an unticked box means no lawful basis, so nothing is written |
| `created_at` | the Function | unix seconds, UTC — evidence of when consent was given |
| `source` | the Function | which page the signup came from, clamped to 64 chars, attribution only |
| `notified_at` | **you, at send time** | when the notice was actually sent |

No IP address, no user agent, no tracking identifier. That is deliberate: it
keeps the lawful basis narrow, and makes an erasure request a single `DELETE`.
Do not add a column to this table without a reason that survives that test.

## 1. Preview a mail-out

```sql
SELECT email, created_at, source
FROM waitlist_signup
WHERE notified_at IS NULL
ORDER BY created_at;
```

`idx_waitlist_pending` exists for exactly this query, so it stays cheap as the
table grows.

## 2. Send, then mark

Send the notice, then mark only the rows you actually sent to. Marking is a
separate step on purpose: if the send fails halfway, the unmarked rows are still
pending and a retry finds them.

```sql
UPDATE waitlist_signup
SET notified_at = strftime('%s','now')
WHERE email IN ('reader@example.com', ...);
```

Send from a `FROM` address on the zone you control — the same constraint the
Function's `NOTIFY_FROM` binding enforces for its best-effort copy.

## 3. Honour a removal request

```sql
DELETE FROM waitlist_signup WHERE email = 'reader@example.com';
```

There is nothing else to erase: no backups are taken by this Function, and D1
has no point-in-time copy configured. Reply to the requester confirming the
removal.

## 4. Retention

The table exists to serve one notice. Once the stable release has gone out and
every row carries a `notified_at`, the table has no further purpose and the
lawful basis has expired — delete it rather than leaving addresses at rest:

```sql
DELETE FROM waitlist_signup WHERE notified_at IS NOT NULL;
```

Do that within a reasonable window after the notice (30 days is a defensible
default), and say so in the notice itself.

## What is NOT built

- **No automated mail-out.** The Function sends only a best-effort *notification
  to the operator's mailbox* when a signup arrives (`SEND_EMAIL` binding); it does
  not email waitlist addresses. The steps above are manual by design — an
  automated mailer would need its own review, and this table's narrow scope is
  easier to defend while a human is in the loop.
- **No admin UI.** Query D1 with `wrangler d1 execute --remote`:
  ```bash
  wrangler d1 execute lummenna-waitlist --remote \
    --command "SELECT COUNT(*) FROM waitlist_signup WHERE notified_at IS NULL"
  ```