# Shiftly database

Updated 2026-11-28. PostgreSQL is the system of record. The applied schema is
defined by immutable files in `migrations/`; code and this summary do not replace
those files.
Local development, CI and rehearsals use PostgreSQL 16. The hosted database is
owner-reported as PostgreSQL 18, and that version has not been rehearsed; see
[DEPLOYMENT.md](DEPLOYMENT.md#configuration-drift-and-compatibility-checks).

## Migration history

Migrations `001` through `037` are present and must run in filename order.

| Range | Purpose |
| --- | --- |
| 001-003 | reports, briefing jobs/results, manager sessions, removal of image submission |
| 004-010 | stores, legacy manager/crew compatibility, Head's Up, store-scoped report identity |
| 011-013 | weekly cache, briefing recovery/leases, runtime worker status |
| 014 | businesses, individual users, memberships, sessions, invitations, recovery and audit |
| 015-016 | business catalog, SKU history, store products/shelves and container amounts |
| 017-018 | count sessions/lines, postings, balances, immutable stock movements and versions |
| 019-020 | recipes/revisions, production logs/requests and production account role |
| 021-022 | package definitions, package SKU links, canonical product and redirect links |
| 023 | store forecasts, forecast jobs and idempotent request records |
| 024 | explicit package/container weight-unit constraints |
| 025 | guarded draft count expansion for active catalog products without shelf assignments |
| 026 | immutable recipe-only ingredient quantities on recipe revisions |
| 027 | recipe ingredient sections; the same catalog product may appear in base and Variegato |
| 028 | store-scoped invoice drafts and line snapshots; immutable closed history, no stock posting |
| 029 | private invoice image jobs, leases, provenance and idempotent upload request mapping |
| 030 | permit explicit owner stock-reset movements without rewriting existing rows or weakening history guards |
| 031 | separate back/front observations for new counts; preserve earlier single-pass evidence and allow guarded draft adoption |
| 032 | permit guarded draft catalog reconciliation; preserve observed conversion references and invalidate old line versions when unobserved references change |
| 033 | retain weighted-each catalog reference and observed mass without changing canonical stock units |
| 034 | permit only a guarded first shelf assignment on an unassigned draft observation |
| 035 | personal daily manager checklists and scoped mutation replay records; independent of inventory |
| 036 | nullable completion metadata and immutable report snapshots on personal checklists; preserves existing drafts |
| 037 | independent Opening/Midday/Closing identities and date-ordered report inbox; preserves prior records as `daily` |

Never edit an applied migration. Add the next numbered migration and document
forward recovery. Back up valuable data before migration and rehearse fresh setup,
upgrade/data preservation, and recovery with disposable databases.

## Ownership and relationships

- `businesses` owns the shared catalog and business-level authority.
- `stores` belongs to a business and owns operational state.
- `account_users`, `business_memberships`, and
  `account_store_memberships` define identity and scope.
- `account_sessions` stores hashes of opaque credentials; invitations and
  password-reset records are server-side, expiring, and single use.
- Reports retain typed display metadata and may reference the verified actor.
  Briefing jobs/results, weekly cache, Head's Up, and worker status support the
  reporting runtime.
- `inventory_products` and `inventory_packages` are business-scoped.
  Historical SKUs, canonical links, and redirects preserve identity.
- Store product/shelf placement is configuration; it does not create stock.
- `inventory_stock_movements` is immutable history.
  `inventory_stock_balances` is the transactionally updated projection.
- Counts snapshot product/configuration and baseline versions. A posted count
  creates stock movement(s); drafts and review do not.
- Recipe revisions and production log ingredient snapshots preserve what was
  confirmed. Recipe revisions also retain `reference_ingredients` as a bounded
  JSON array of names, exact decimal quantities, units and an optional section.
  Catalog ingredient rows use `(revision_id, product_id, section)` as their key.
  Sections are `base` (the default for earlier data) and `variegato`. The same
  product in both sections still deducts from one product stock total. These recipe-only rows
  have no catalog identity and never generate stock deductions. Idempotency
  request tables prevent duplicate posting.
- Forecast records, jobs, and request keys are store scoped. Forecast output is
  advisory and does not mutate balances.
- `daily_manager_checklists` owns one personal record per store, named account,
  explicit calendar date and walkthrough kind. A composite business/store foreign key protects
  tenant scope. The draft contains bounded checkbox, shift, note and tasting
  content, a version, template version and last-saved actor/timestamp.
  `daily_manager_checklist_requests` links to that same business/store/account/day/kind,
  recording request fingerprints and exact committed responses. A write
  checks fresh selected-store authority, serializes against concurrent mutation,
  and commits the new optimistic version and replay record together. Blank reads
  do not insert rows. Completion stores a report ID, completion time and immutable
  template/data snapshot on the same personal row, atomically with its new version
  and replay record. Completed rows reject later editing. Report lists use a bounded
  store-scoped date/completion index. Migration 037 marks existing records and
  replay links `daily` without changing original columns or immutable snapshots.
  New kinds are `opening`, `midday`, and `closing`; new `daily` inserts are rejected.
  Stock and legacy shift-report tables are unaffected.

Foreign keys and composite business/store constraints prevent cross-scope links.
Application authorization remains required; a foreign key alone is not access
control. Quantity, count and production rules are maintained in
[INVENTORY.md](INVENTORY.md).

## Quantity and history invariants

SKUs and barcodes are strings so leading zeros survive. New product base units
are `each`, `g`, and `kg`; package and container labels may also record `lb`
(migration 024), but stored amounts are canonical base-unit values. Exact `NUMERIC`
arithmetic is authoritative; clients send decimal strings. Package/container sizes
describe conversion or a full container, not current stock.

Migration 033 adds nullable `weight_per_each_kg` to catalog/count-product records
and `quantity_kg` to count observations. Existing rows remain null without changing
their quantities. Weighted item stock stays in `each`; submitted mass is preserved
separately with nine decimal places and a 24-digit integer bound. Migration 034
allows only an explicit first shelf assignment on an Unassigned draft observation;
the guard requires an active matching placement and unchanged measurement evidence.
Both migrations are additive and leave completed history intact.

The first posted count establishes a balance without inventing a prior zero.
Uncounted differs from explicitly counted zero. All required count lines must be
complete, and stale balance/configuration versions must fail rather than overwrite
newer work. Corrections and reversals append linked history; posted rows are not
silently rewritten or deleted.

Referenced products and packages are archived or redirected instead of erased.
Historical recipe, count, movement, and production snapshots retain the conversion
facts used at the time.

## Operation and recovery

Run migrations as an explicit release step:

```sh
python -m backend.shiftly.runtime.migrate
```

API/worker startup checks schema readiness and must not race to apply migrations.
Runtime commands and hosted sequencing are in [DEPLOYMENT.md](DEPLOYMENT.md);
disposable test/recovery database commands are in [TESTING.md](TESTING.md).
`TEST_DATABASE_URL` must never fall back to `DATABASE_URL`.

Apply migration 030 before serving the owner reset endpoint. The migration changes
constraints only and preserves existing quantities and history. Once reset records
exist, retain their movement kind and zero-result constraint even if the temporary
button and endpoint are retired. Do not roll back by deleting reset history or
restoring the older kind constraint over those records.

Apply migration 036 before serving checklist completion/report endpoints. It adds
nullable completion fields; existing drafts and mutation history are preserved.
Back up and rehearse restoration before upgrading a populated database. Recovery
should keep completed snapshots and their immutability guard: do not delete
completed reports or rewrite them into editable drafts as a rollback shortcut.

Apply migration 037 before serving the shift-selector API. It widens checklist
identity and the replay foreign key to include walkthrough kind. Preserve existing
`daily` drafts, reports and request history; do not duplicate them into the new
shifts. Once multiple walkthroughs exist for one day, an older one-record-per-day
application cannot safely interpret them. Prefer a forward fix with the widened
identity and immutable report snapshots retained.

Hosted backup availability, restore timing, migration rehearsal, and the contents
of any production database are operational evidence and are not asserted here.
