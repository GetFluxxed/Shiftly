"""Daily checklist completion and immutable report inbox."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb
from fastapi.testclient import TestClient

from backend.shiftly.checklists import validation
from backend.shiftly.app import create_app
from backend.shiftly.identity.primitives import hash_store_code, password_hash
from config import Settings
from backend.shiftly.identity.contracts import IdentityError
from backend.shiftly.runtime.migrate import MIGRATIONS, migrate
from test_checklists import DAY, PATH, auth, payload, read, write


COMPLETE = PATH + "/complete"
REPORTS = "/api/mobile/checklists/reports"


def completion(i, **changes):
    return {"expectedStoreId": i.stores[0], "date": DAY, "walkthrough": "closing", "version": 1, "requestId": str(uuid4()), **changes}


def finish(i, fields, name="manager"):
    return i.client.post(COMPLETE, headers=auth(i, name), json=fields)


def inbox(i, name="manager", cursor=None, headers=None):
    return i.client.get(REPORTS, headers=headers or auth(i, name), params={"cursor": cursor} if cursor else {})


def detail(i, report_id, name="manager", headers=None):
    return i.client.get(f"{REPORTS}/{report_id}", headers=headers or auth(i, name))


def complete_draft(i, name="manager", **changes):
    draft = payload(i, checkedIds=list(validation.ITEM_IDS), **changes)
    saved = write(i, draft, name)
    assert saved.status_code == 200, saved.text
    return saved.json()


def test_completion_publishes_immutable_snapshot_and_store_inbox(inventory, monkeypatch):
    i = inventory
    assert inbox(i).json() == {"items": [], "nextCursor": None}
    notes = {**validation.empty()["notes"], "handoff": "Count spoons tomorrow"}
    tastings = [{"flavor": "Vanilla", "consistency": "Firm", "notes": "Excellent"}, *validation.empty()["tastings"][1:]]
    draft = complete_draft(i, notes=notes, tastings=tastings)
    assert draft["completedAt"] is None and draft["reportId"] is None
    assert inbox(i).json()["items"] == []
    request = completion(i)
    result = finish(i, request)
    assert result.status_code == 200, result.text
    snapshot = result.json()
    assert snapshot["version"] == 2 and snapshot["reportId"] and snapshot["completedAt"]
    assert snapshot["completedAt"] == snapshot["updatedAt"]
    assert snapshot["notes"] == notes and snapshot["tastings"] == tastings
    assert snapshot["checkedIds"] == list(validation.ITEM_IDS)
    assert snapshot["template"] == validation.TEMPLATE
    assert snapshot["updatedBy"] == {"userId": i.users["manager"], "displayName": "manager"}
    assert read(i).json() == snapshot
    assert read(i, "owner").json()["version"] == 0
    assert finish(i, request).json() == snapshot

    assert inbox(i, "owner").json() == {"items": [{
        "id": snapshot["reportId"], "storeId": i.stores[0], "userId": i.users["manager"],
        "date": DAY, "walkthrough": "closing", "managerName": "manager", "shift": "Closing", "completedAt": snapshot["completedAt"],
        "checkedCount": 31, "totalCount": 31,
    }], "nextCursor": None}
    assert detail(i, snapshot["reportId"], "owner").json() == snapshot
    assert inbox(i, "foreign").json()["items"] == []
    assert detail(i, snapshot["reportId"], "foreign").status_code == 404
    headers = {"Authorization": f"Bearer {i.second}"}
    assert inbox(i, headers=headers).json()["items"] == []
    assert detail(i, snapshot["reportId"], headers=headers).status_code == 404
    assert detail(i, str(uuid4())).status_code == 404
    with i.connect() as db:
        db.execute("UPDATE account_users SET display_name='Changed name' WHERE id=%s", (i.users["manager"],))
        assert db.execute("SELECT count(*) FROM inventory_stock_movements").fetchone()[0] == 0
    # A later template/account change cannot change the completed report.
    monkeypatch.setattr(validation, "TEMPLATE", {**validation.TEMPLATE, "title": "Changed template"})
    assert detail(i, snapshot["reportId"]).json() == snapshot
    assert read(i).json() == snapshot
    assert inbox(i).json()["items"][0]["managerName"] == "manager"
    assert finish(i, request).json() == snapshot

    # The invariant is enforced by PostgreSQL too, not just the API.
    with pytest.raises(psycopg.errors.CheckViolation):
        with i.connect() as db:
            db.execute("UPDATE daily_manager_checklists SET draft='{}'::jsonb WHERE report_id=%s",
                       (snapshot["reportId"],))


def test_completion_requires_saved_full_current_personal_checklist(inventory):
    i = inventory
    assert finish(i, completion(i, version=0)).status_code == 409
    incomplete = write(i, payload(i, checkedIds=list(validation.ITEM_IDS[:-1])))
    assert incomplete.status_code == 200
    assert finish(i, completion(i)).json()["errorCode"] == "state_conflict"
    assert inbox(i).json()["items"] == []
    full = write(i, payload(i, version=1, checkedIds=list(validation.ITEM_IDS)))
    assert full.status_code == 200
    assert finish(i, completion(i)).json()["errorCode"] == "stale_record"
    assert finish(i, completion(i, version=0), "owner").status_code == 409
    assert finish(i, completion(i, version=2, userId=i.users["manager"])).status_code == 400
    assert finish(i, completion(i, version=2, expectedStoreId=i.stores[1])).json()["errorCode"] == "store_context_changed"

    request = completion(i, version=2)
    snapshot = finish(i, request)
    assert snapshot.status_code == 200
    assert write(i, payload(i, version=3)).json()["errorCode"] == "state_conflict"
    assert finish(i, completion(i, version=3)).json()["errorCode"] == "state_conflict"
    assert finish(i, {**request, "version": 3}).json()["errorCode"] == "state_conflict"
    assert write(i, payload(i, version=3, requestId=request["requestId"])).json()["errorCode"] == "state_conflict"
    assert read(i).json() == snapshot.json()
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM daily_manager_checklists WHERE report_id IS NOT NULL").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM daily_manager_checklist_requests").fetchone()[0] == 3


def test_completion_and_reports_recheck_authorization(inventory):
    i = inventory
    complete_draft(i)
    request = completion(i)
    snapshot = finish(i, request).json()
    for role in ("crew", "noinventory", "delegate"):
        assert finish(i, completion(i), role).status_code == 403
        assert inbox(i, role).status_code == 403
        assert detail(i, snapshot["reportId"], role).status_code == 403
    assert i.client.get(REPORTS).status_code == 401
    with i.connect() as db:
        db.execute("UPDATE account_store_memberships SET role='crew' WHERE user_id=%s", (i.users["manager"],))
    assert finish(i, request).status_code == 403
    assert inbox(i).status_code == 403
    assert detail(i, snapshot["reportId"]).status_code == 403


def test_complete_concurrent_idempotent_single_report(inventory):
    i = inventory
    complete_draft(i)
    service = i.client.app.state.context.services.checklists
    request = completion(i)
    def submit(fields):
        try:
            return service.complete(i.tokens["manager"], fields)
        except IdentityError as exc:
            return exc.reason
    with ThreadPoolExecutor(3) as pool:
        outcomes = list(pool.map(submit, [request, request, completion(i)]))
    assert outcomes[0] == outcomes[1]
    assert isinstance(outcomes[0], dict) or isinstance(outcomes[2], dict)
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM daily_manager_checklists WHERE report_id IS NOT NULL").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM daily_manager_checklist_requests").fetchone()[0] == 2
    assert len(inbox(i).json()["items"]) == 1


def test_reports_bounded_keyset_pagination(inventory):
    i = inventory
    service = i.client.app.state.context.services.checklists
    for offset in range(51):
        day = (date.fromisoformat(DAY) + timedelta(days=offset)).isoformat()
        draft = service.save(i.tokens["manager"], payload(i, date=day, checkedIds=list(validation.ITEM_IDS)))
        service.complete(i.tokens["manager"], completion(i, date=day, version=draft["version"]))
    page = inbox(i).json()
    assert len(page["items"]) == 50 and page["nextCursor"]
    tail = inbox(i, cursor=page["nextCursor"]).json()
    assert len(tail["items"]) == 1 and tail["nextCursor"] is None
    items = page["items"] + tail["items"]
    assert len({item["id"] for item in items}) == 51
    assert items == sorted(items, key=lambda item: (item["date"], item["completedAt"], item["id"]), reverse=True)
    assert inbox(i, cursor="invalid").status_code == 400
    assert inbox(i, cursor="a"*161).status_code == 400


def test_036_upgrade_preserves_035_draft_and_replay(empty_database, tmp_path):
    before = tmp_path / "before-reports"
    before.mkdir()
    for migration in MIGRATIONS.glob("*.sql"):
        if migration.name < "036_":
            shutil.copy2(migration, before / migration.name)
    connect = lambda: psycopg.connect(empty_database)
    migrate(connect, directory=before)
    draft = {**validation.empty(), "shift": "Opening", "checkedIds": [validation.ITEM_IDS[0]]}
    request_id = str(uuid4())
    with connect() as db:
        business = db.execute("INSERT INTO businesses(name) VALUES('Existing business') RETURNING id").fetchone()[0]
        store = db.execute("INSERT INTO stores(name,access_code_hash,business_id,accounts_enabled) VALUES('Store',%s,%s,true) RETURNING id",
                           (hash_store_code("store"), business)).fetchone()[0]
        user = db.execute("INSERT INTO account_users(username,display_name,password_hash,password_salt) VALUES('manager','Manager',%s,'salt') RETURNING id",
                          (password_hash("inventory-password", "salt"),)).fetchone()[0]
        db.execute("INSERT INTO account_store_memberships(user_id,store_id,business_id,role) VALUES(%s,%s,%s,'manager')",
                   (user, store, business))
        timestamp = db.execute(
            """INSERT INTO daily_manager_checklists
              (business_id,store_id,user_id,checklist_date,version,template_version,draft,updated_by,updated_by_name)
              VALUES(%s,%s,%s,%s,1,1,%s,%s,'Manager') RETURNING updated_at""",
            (business, store, user, DAY, Jsonb(draft), user),
        ).fetchone()[0]
        result = {"storeId": store, "userId": user, "date": DAY, "version": 1, "templateVersion": 1,
                  "template": validation.TEMPLATE, "updatedAt": timestamp.isoformat(),
                  "updatedBy": {"userId": user, "displayName": "Manager"}, **draft}
        fingerprint = validation.fingerprint(store, DAY, 0, draft)
        db.execute("""INSERT INTO daily_manager_checklist_requests
                   (business_id,store_id,actor_user_id,checklist_date,request_id,fingerprint,result)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                   (business, store, user, DAY, request_id, fingerprint, Jsonb(result)))
    assert migrate(connect) == [name for name in sorted(path.name for path in MIGRATIONS.glob("*.sql")) if name >= "036_"]
    assert migrate(connect) == []
    with connect() as db:
        row = db.execute("SELECT draft,version,updated_at,completed_at,report_id,report_snapshot FROM daily_manager_checklists").fetchone()
        assert row == (draft, 1, timestamp, None, None, None)
        assert db.execute("SELECT fingerprint,result FROM daily_manager_checklist_requests").fetchone() == (fingerprint, result)

    app = create_app(
        settings=Settings(database_url=empty_database, secure_cookies=False),
        connection_factory=connect, provider=lambda *_: {"status": "accepted"},
    )
    token = app.state.context.services.accounts.login(
        "store", "manager", "inventory-password", client_key="pre036-replay"
    ).token
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        original = {**{k: v for k, v in draft.items() if k != "shift"}, "expectedStoreId": store, "date": DAY, "walkthrough": "daily", "version": 0, "requestId": request_id}
        replay = client.post(PATH, headers=headers, json=original)
        assert replay.status_code == 200, replay.text
        assert replay.json() == {**result, "completedAt": None, "reportId": None, "walkthrough": "daily"}
        assert client.get(PATH, headers=headers, params={"date": DAY, "walkthrough": "daily"}).json() == replay.json()
        collision = client.post(COMPLETE, headers=headers, json={
            "expectedStoreId": store, "date": DAY, "walkthrough": "daily", "version": 1, "requestId": request_id,
        })
        assert collision.status_code == 409 and collision.json()["errorCode"] == "state_conflict"


def test_native_completion_and_report_helpers_against_real_backend(inventory):
    """Bridge production TS request helpers to real FastAPI + PostgreSQL."""
    i = inventory
    notes = {**validation.empty()["notes"], "handoff": "Confirm freezer temperature"}
    tastings = [{"flavor": "Pistachio", "consistency": "Smooth", "notes": "Fresh"},
                *validation.empty()["tastings"][1:]]
    draft = complete_draft(i, notes=notes, tastings=tastings)
    assert draft["completedAt"] is None
    script = r"""
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { loadChecklistDay, loadChecklist, prepareCompletion, completeChecklist, loadChecklistReports,
  loadChecklistReport } from './src/checklists/api.ts';

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const input = lines[Symbol.asyncIterator]();
const receive = async () => {
  const line = await input.next();
  assert(!line.done);
  return JSON.parse(line.value);
};
const request = async (path, options) => {
  console.log(JSON.stringify({path, options}));
  return await receive();
};
const { draft, ownerId } = await receive();
const day = await loadChecklistDay(request, draft.storeId, draft.date, draft.userId);
assert.deepEqual(day.walkthroughs.map(status => status.walkthrough), ['opening','midday','closing']);
assert.equal(day.walkthroughs.find(status => status.walkthrough === 'closing').checkedCount, 31);
assert.equal(day.walkthroughs.find(status => status.walkthrough === 'opening').version, 0);
const initial = await loadChecklist(request, draft.storeId, draft.date, draft.userId, draft.walkthrough);
assert.deepEqual(initial, draft);
const completion = prepareCompletion(initial);
const completed = await completeChecklist(request, completion, initial.userId);
assert.equal(completed.version, initial.version + 1);
assert(completed.reportId && completed.completedAt);
assert.deepEqual(completed.notes, initial.notes);
assert.deepEqual(completed.tastings, initial.tastings);
assert.deepEqual(await completeChecklist(request, completion, initial.userId), completed);
const refreshed = await loadChecklistDay(request, draft.storeId, draft.date, draft.userId);
assert.equal(refreshed.walkthroughs.find(status => status.walkthrough === 'closing').reportId, completed.reportId);
assert.equal(refreshed.walkthroughs.find(status => status.walkthrough === 'opening').version, 0);

// Report is a cross-manager read: owner is the viewer, manager is the author.
const page = await loadChecklistReports(request, initial.storeId, ownerId);
assert.equal(page.items.length, 1);
assert.equal(page.nextCursor, null);
const summary = page.items[0];
assert.equal(summary.id, completed.reportId);
assert.equal(summary.userId, initial.userId);
assert.notEqual(summary.userId, ownerId);
assert.equal(summary.checkedCount, 31);
const detail = await loadChecklistReport(request, summary, initial.storeId, ownerId);
assert.deepEqual(detail, completed);
assert.deepEqual(detail.notes, initial.notes);
lines.close();
console.log(JSON.stringify({ done: true }));
"""
    root = Path(__file__).resolve().parents[2]
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
    node = os.environ.get("NATIVE_TEST_NODE", str(bundled) if bundled.is_file() else "node")
    process = subprocess.Popen(
        [node, "--import", "tsx", "--input-type=module", "-e", script],
        cwd=root / "apps/mobile", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, bufsize=1,
    )
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)

        def send(value):
            process.stdin.write(json.dumps(value) + "\n")
            process.stdin.flush()

        def receive():
            assert selector.select(timeout=30), "Native checklist completion helper did not respond."
            line = process.stdout.readline()
            assert line, process.stderr.read()
            return json.loads(line)

        def forward(path, actor, method, query=None):
            event = receive()
            assert event["path"] == path
            options = event["options"]
            assert options["expectedActor"] == {"userId": i.users[actor], "storeId": i.stores[0]}
            assert options.get("method", "GET") == method
            body = options.get("body")
            assert options.get("query") == query
            if method == "POST":
                assert set(body) == {"expectedStoreId", "date", "walkthrough", "version", "requestId"}
                response = i.client.post("/api/mobile" + path, headers=auth(i, actor), json=body)
            else:
                assert body is None
                response = i.client.get("/api/mobile" + path, headers=auth(i, actor),
                                        params=options.get("query"))
            assert response.status_code == 200, response.text
            result = response.json()
            send(result)
            return body, result

        try:
            send({"draft": draft, "ownerId": i.users["owner"]})
            forward("/checklists/day", "manager", "GET", {"date": DAY})
            forward("/checklists/daily", "manager", "GET", {"date": DAY, "walkthrough": "closing"})
            first_body, snapshot = forward("/checklists/daily/complete", "manager", "POST")
            same_body, replay = forward("/checklists/daily/complete", "manager", "POST")
            assert same_body == first_body and replay == snapshot
            assert snapshot["version"] == 2 and snapshot["reportId"] and snapshot["completedAt"]
            assert snapshot["walkthrough"] == "closing"
            forward("/checklists/day", "manager", "GET", {"date": DAY})
            _, page = forward("/checklists/reports", "owner", "GET")
            assert page["items"][0]["id"] == snapshot["reportId"]
            assert page["items"][0]["managerName"] == "manager"
            _, result = forward("/checklists/reports/" + snapshot["reportId"], "owner", "GET")
            assert result == snapshot
            assert result["notes"] == notes and result["tastings"] == tastings
            assert result["shift"] == draft["shift"]
            assert receive() == {"done": True}
            process.stdin.close()
            assert process.wait(timeout=30) == 0, process.stderr.read()
            with i.connect() as db:
                assert db.execute("SELECT count(*) FROM daily_manager_checklists WHERE report_id IS NOT NULL").fetchone()[0] == 1
                assert db.execute("SELECT count(*) FROM daily_manager_checklist_requests").fetchone()[0] == 2
            assert read(i, "owner").json()["version"] == 0
            assert inbox(i, "foreign").json()["items"] == []
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
