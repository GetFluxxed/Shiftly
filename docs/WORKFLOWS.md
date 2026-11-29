# Workflows: browser and mobile

Reviewed against source revision `df53f98` on 2026-10-21. This document maps each
user workflow to the browser and native clients, who can reach it, and where the
two clients intentionally or currently differ. It describes source behavior only;
deployment and device status are in
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md#status-matrix).

- **Browser:** root HTML/JS pages served by FastAPI (`backend/shiftly/api/static.py`)
  and by the legacy `server.py`. Page access is decided server-side in
  `backend/shiftly/app.py` (`_default_page_access_provider`) and `server.py`.
- **Mobile:** Expo Router routes in `apps/mobile/app/`, screens in
  `apps/mobile/src/`. Tab visibility is in `apps/mobile/app/(app)/_layout.tsx`.
  The native API (`/api/mobile`) exists only on the FastAPI runtime.
- Hidden buttons and tabs are usability features. The server rechecks every
  capability; see [SECURITY.md](SECURITY.md#roles-and-capabilities).

A workflow missing from one client is recorded here as a fact. It is a parity
requirement only where the [implementation plan](IMPLEMENTATION_PLAN.md) says so.

## Entry and navigation

| Aspect | Browser | Mobile |
| --- | --- | --- |
| Sign-in | `/` username + password | `sign-in` username + password |
| Activation / password recovery | `/activate.html` (token in URL fragment or typed) | `activate` (code typed) |
| Landing after sign-in | Production role → `production.html`; `reports.view` → `manager.html`; `reports.submit` → `crew.html`; `production.view` → `production.html`; otherwise `accounts.html` | Always `today` |
| Navigation model | Separate pages linked from each page's menu | Tabs: Today, Reports, Inventory, Production, Store, Account (each shown only when allowed); feature stacks open from tiles |
| Public pages | `/about.html` product page | None |

### Mobile tab visibility

Feature Back controls return to the immediate page that opened them. This includes
cross-section links such as Owner tools → Team or Time Tracking and Incoming →
Invoices. Direct links use a feature's canonical parent; Production Review returns
to the production run. Completed production opens its log with Production History
as the return destination. At a top-level tab, native Back returns to Today.

Android system Back and iOS stack Back use the same page action, including local
scanner steps, report details, settings panels, and pending-action guards. Modal
close handlers retain their existing unsaved-change checks. Return context is
bounded device UI state, revalidated during restoration, and grants no access.

| Tab | Shown to |
| --- | --- |
| Today | Everyone |
| Reports | `reports.submit` or `reports.view` (not Production role) |
| Inventory | `inventory.view` |
| Production | Production role only; other roles with `production.view` open it from a Today tile |
| Store | Managers and owners |
| Account | Everyone |

## Workflow matrix

Status: **Both** = available on both clients; **Mobile only** / **Browser only**;
**Partial** = both clients have the workflow, but one exposes less.

| Workflow | Browser | Mobile | Who (server-enforced) | Status |
| --- | --- | --- | --- | --- |
| Submit a shift report | `crew.html` | Reports → Write a report | `reports.submit` | Both |
| Shift report inbox with AI briefing | `manager.html` Inbox + Briefing | Reports → Shift reports | `reports.view` | Both |
| Weekly Overview | `manager.html` | — | `reports.view` | Browser only |
| Manager roster with last sign-in | `manager.html` Management panel | Last sign-in on each member's detail screen | `reports.view` (browser); `memberships.manage` (mobile) | Partial |
| Read Heads Up | `crew.html`, `manager.html` | Today card, `heads-up` | Manager, crew, production roles | Both |
| Edit Heads Up | `manager.html` dialog | Store → Heads Up | Manager role only | Both |
| Account profile, password, sign out everywhere | `accounts.html` | Account | Any signed-in account | Both |
| Daily manager walkthrough | — | Today → Checklists | Manager or owner; personal selected-store/day/walkthrough records only | Mobile only |
| Completed checklist reports | — | Reports → Checklists | Manager or owner with `reports.view`; selected-store completions only | Mobile only |
| Switch store | `accounts.html` | Account → Switch store; Today → Change store | Owner/admin with more than one authorized store | Both |
| Team list, edit role/permissions, remove access | `accounts.html` People & permissions | Store → Team members → member | `memberships.manage`; role limits in [SECURITY.md](SECURITY.md#roles-and-capabilities) | Both |
| Invite a new person / reissue code | `accounts.html` | Store → Build team → Invite; member → Reissue | `memberships.manage` | Both |
| Add an existing account to a store | `accounts.html` | Store → Build team → Add an existing account | Owner/admin with `memberships.manage` | Both |
| Business delegation, ownership transfer, suspend/restore | `accounts.html` Business access | Store/Today → Owner tools → member | Owner | Both |
| Store sign-in cutover review | — | Owner tools → Review store sign-in | Owner | Mobile only |
| Store hub and access summary | — | Store; Store → Store access | Managers and owners | Mobile only |
| Record production: choose batches → review → confirm | `production.html` Today + Review | Production → Record today's production → Review | `production.submit` | Both |
| Recipe book | `production.html` Recipes (read-only list) | Recipe list and detail | `production.view` | Partial |
| Create or edit a recipe | — (API supports it; page does not) | Production → New recipe; recipe → Edit recipe | `recipes.manage` | Mobile only |
| Production history | `production.html` History (list) | History list and log detail | `production.view` | Partial |
| Reverse a production log | — (API supports it; page does not) | Log detail → Reverse | `production.manage` | Mobile only |
| Production reports and advisory forecast | — | Reports → Production reports | `forecasts.view` + `reports.view` + `production.view` + `inventory.view` | Mobile only |
| Inventory hub | `inventory.html` "coming soon" placeholder | Inventory | `inventory.view` | Mobile only |
| Company catalog: list, detail, add/edit, archive/restore | — | Inventory → Catalog | View: `inventory.view`; change: `catalog.manage` | Mobile only |
| Barcode lookup and scan-to-catalog | — | Catalog → Scan product | Lookup: `inventory.view`; create: `catalog.manage` | Mobile only |
| Packages & barcodes; correct a product's counting unit | — | Product → Packages & barcodes / Change | `catalog.manage` | Mobile only |
| Combine a duplicate catalog item | — | Packages & barcodes → Combine items | Owner | Mobile only |
| Shelves: create, rename, assign products | — | Inventory → Open Shelves | View: `inventory.view`; change: `configuration.manage` | Mobile only |
| Count inventory: start, enter, review | — | Inventory → Begin Count | `counts.submit` | Mobile only |
| Post, reopen or cancel a count | — | Count → review | `counts.approve` | Mobile only |
| Current stock and product stock detail; count history | — | Inventory → Current Inventory | `inventory.view` | Mobile only |
| Temporary stock reset with confirmation | — | Current Inventory → Reset inventory | Owner only | Zero selected-store balances; preserve configuration and history |

Heads Up is store staff communication. Owners and administrators can neither read
nor edit it on either client (`backend/shiftly/stores/repository.py`).

## Native daily manager checklist

Managers and owners open Checklists from the sixth Today tile (Account remains
available in the bottom navigation; no new tab is added). Each person has their
own **Opening**, **Midday**, and **Closing** walkthroughs at the selected store
for the phone's current local calendar day. A compact selector shows each one's
progress or completion; every walkthrough uses the same current 31-item template.
The daily template covers store walkthrough, food quality, uniform and appearance,
manager tasks, gelato quality, and follow-up/accountability, including all 31 checkbox
items, three tasting entries and notes. The selected walkthrough supplies the
shift label; there is no free-text shift editor. The most recent successful save is
retained on the server, including across an app restart. Another person's record
is private while in progress, even within the same store.

Checklist items can be checked and unchecked; section completion and overall
progress use the same checked items. Notes and tasting entries are editable
without requiring a checkbox to be complete. Focus/foreground and date changes
refresh the current day. Save errors remain visible and retries use the original
request identity for unchanged data; stale versions require a fresh read rather
than overwriting another device's work. No offline checklist queue or inventory
posting is included. Unsaved note/tasting drafts restore only against the original
account/store/day/walkthrough/version; a newer server version discards the stale
editor. Switching walkthroughs is blocked while an editor, confirmation or
unresolved write is open; save or cancel the edit, or recover the write first.

After all 31 checks are saved, **Complete checklist** asks for confirmation. This
allows the manager to finish optional notes and tasting details before submission.
Completion creates one immutable report and marks only the selected walkthrough
complete. Opening completion leaves Midday and Closing available with independent
checks and notes. They can be completed in any order. Submitted walkthroughs remain
readable but cannot be edited or submitted again. The next local day starts three
fresh walkthroughs. Pre-existing daily records remain available as **Earlier
walkthrough**, without being relabeled or copied into one of the new shifts.

Reports has three inbox options: Shift, Production, and **Checklists**. The last
is available to managers and owners with `reports.view` at the selected store.
It groups completed walkthroughs from that store by checklist date, newest date
first, in one compact card per day. The date and report count appear once in the
card header; divided rows underneath show Opening, Midday or Closing, manager
and completion time. Tap a row to open the full checklist and notes.
Opening/Midday/Closing are ordered within each visible date group. Lists remain
bounded to 50 reports per page; a large date group can continue on the next page. Report details preserve the
submitted checklist sections, note field labels and tasting entries; empty notes
are omitted. Drafts remain private. These reports do not enter AI briefings or
change inventory.

## Native counts

Count inventory keeps the existing compact list, search and entry modal. New
counts use one observation per existing shelf placement, or one **Unassigned**
line when no placement exists. There is no required BOH/FOH pass. The entry modal
supports up to three amount sets, each with compact stacked **Container**,
**Units** and **KG** inputs. Container uses a configured case, or the designated
container when there is no case. Units uses the remaining configured sleeve or
package options, with individual items available for `each` products. Captions
show the container size and known package relationships. Unavailable input types
stay disabled until the product has the necessary reference. The pencil, item
weight and first shelf-assignment actions remain in the modal header.

The plus action adds an optional set, up to two extras. Populated fields are saved
as one ordered, flat list of at most nine atomic measurements; blank fields are
omitted. Weighted `each` products support fractional items and kg. One saved
amount, including explicit zero, completes a line; other uncounted lines block
submission and posting.

Count entry and review share the compact **Find a product** search bar. Name or
SKU matches update as staff type, with a short delay and no search-button step.
Clearing restores the full list, and a new review search starts at its first page.
Each screen remembers its own search when staff navigate away and return.
Review uses the same unboxed, separated rows as Count, with current quantity at
the right and comparison details underneath. Back, Count options and the applicable
Submit or Finalize action appear in the top toolbar.

Older `back_front` counts remain readable with their previous required front
behavior when explicitly requested through the legacy API. The current count UI
does not offer a conversion action and never rewrites posted history.

Count options stays available on an unfinished count and review. It offers the
existing Add product flow to authorized catalog editors and cancellation to count
approvers. Returning to the count incorporates new products and refreshes safe
product setup changes. Products with saved observations retain their original
package sizes and quantities; uncounted products receive updated sizes. Pending
entries sync first. Review remains visible throughout with synced saved amounts.
Cancel also preserves queued observations before closing the count and never
requires discarding them merely because product setup changed.

Within a draft count entry, catalog editors can choose **Edit amount** to open
the existing measurement editor in the same sheet. Saving or cancelling returns
to that entry with its typed quantity intact. Saved count entries sync before
editing; after a product save, the count refreshes before accepting another
quantity. Uncounted products can use the new size immediately. Products with any
saved observation retain their original size for the whole count. If the product
save succeeds but count refresh fails, **Retry count update** retries only the
refresh; staff can still close the sheet and return later.

The entry header keeps the same pencil icon beside its status. An item-based
product also has the same weight icon for **Set/Edit item weight**, opening the
measurement editor at its weight field. Once configured, the new amount rows accept
individual items or kilograms and show kg with item equivalents, including fractions.
Historical entries also retain their grams input. An
eligible Unassigned entry has the same **Assign shelf** icon. Its searchable,
paged picker uses existing shelves and returns to the same entry with typed input
intact. Assigning does not complete an uncounted entry. Shelf writes are online,
versioned and safely retryable; uncertain assignments require a count refresh
before continuing, but the user can still close the modal.

## Native Reports

Reports uses a compact Shift/Production selector, a Write action in the page
header, and a refresh icon beside each inbox heading. Report rows retain their
store, date, author and status so reports remain identifiable in a short list.
Reading a report or writing a shift report opens a bottom sheet on phones and a
centered dialog on larger screens. Closing a detail returns to the same list
position. Closing the writer keeps its device-scoped draft; Discard draft clears
it. Sending locks dismissal, and an unconfirmed send still requires checking the
inbox or with a manager before another submission. Submit-only staff enter the
writer directly and close back to the page that opened Reports.

Authorized production viewers open Forecast from the list for store history, or
from a report for that report's forecast. The report and forecast share one dialog;
closing a report forecast returns to its report. Opening or refreshing a forecast
only reads existing information. Paid generation still requires an explicit
Request forecast or Regenerate forecast action and the existing capabilities.

## Time Tracking device demo

Owners open Today → Owner tools → Time Tracking in the native app. Names need no
accounts; the roster, shift history and timer timestamps stay in the existing
account/store-scoped device checkpoint. This is a local demo, with no browser
compatibility-page equivalent, account-linked delivery or push notifications.

Tap a member name to open details. The modal has the original independent 3:30
and 5:30 timers plus a separate **Breaks** section with **10 min** and **30 min**
controls. Each break has its own countdown and reset confirmation. Breaks require
clock-in, continue while the modal is closed or the app is backgrounded, and stop
at clock-out. A new shift starts with fresh timers. Starting or resetting a break
does not pause other timers or deduct time from shift totals. Existing saved
rosters remain valid; the optional break state is added only when used.

Above three members the roster uses compact rows; up to three it shows expanded
timer cards. Break controls stay inside the member modal in both layouts. Names,
shift history and confirmed removal are managed through the same modal.

## Partial implementations

- **Browser inventory:** `inventory.html` is reachable with `inventory.view` but
  shows only a placeholder. No browser inventory workflow exists.
- **Browser production:** the page records production and lists recipes and
  history. The browser `/api/production` routes also accept recipe creation/edits
  and reversal, but no browser screen exposes them.
- **Manager roster:** the browser panel lists managers by last sign-in. Mobile
  shows a selected member's last sign-in inside team administration and orders the
  team list by recent sign-in.
- **Weekly Overview:** browser only. Adding it to the native Reports area is an
  approved parity item (see the [roadmap](IMPLEMENTATION_PLAN.md#roadmap)).
- **Camera:** native barcode scanning only. The browser-rendered test harness uses
  manual code entry; there is no browser camera workflow.

## Intentional platform differences

- **Inventory and recipe authoring are native-first.** Accepted direction: build
  inventory screens natively; do not redirect them to the browser or start a
  separate React web rewrite. Whether the browser placeholder should gain
  workflows or be removed is an [open decision](IMPLEMENTATION_PLAN.md#open-owner-decisions).
- **Production staff** get a dedicated Production tab on mobile and land on
  `production.html` in the browser. They have no Reports, Store or Heads Up editing
  on either client.
- **Admins** have no Store tab; they reach team administration from Account →
  Team administration.
- **Device features:** native-only SecureStore sessions, workspace restoration and
  the barcode camera. Browser sessions are HttpOnly cookies.
- **Workspace restoration** (mobile) keeps the last screen and unsaved input on the
  device for up to seven days. It is not offline submission; Save, Submit and
  Confirm still require the server. Browser production keeps only its current
  draft in `sessionStorage`.
- **Runtime:** browser pages also run on the legacy `server.py`; the native app
  requires the FastAPI runtime. Hosted availability is tracked in
  [DEPLOYMENT.md](DEPLOYMENT.md#hosted-environment-observations).
