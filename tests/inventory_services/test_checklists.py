from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
from uuid import uuid4

import psycopg

from backend.shiftly.checklists.validation import ITEM_IDS, NOTE_IDS, TEMPLATE, empty
from backend.shiftly.runtime.migrate import MIGRATIONS, migrate


PATH = "/api/mobile/checklists/daily"
DAY = "2026-11-28"


def auth(inventory, name):
    return {"Authorization": f"Bearer {inventory.tokens[name]}"}


def read(i, name="manager", day=DAY, headers=None, walkthrough="closing"):
    return i.client.get(PATH, headers=headers if headers is not None else auth(i, name), params={"date": day, "walkthrough": walkthrough})


def payload(i, **changes):
    return {**{k: v for k, v in empty().items() if k != "shift"}, "expectedStoreId": i.stores[0], "date": DAY, "walkthrough": "closing", "version": 0,
            "requestId": str(uuid4()), **changes}


def write(i, fields, name="manager"):
    return i.client.post(PATH, headers=auth(i, name), json=fields)


def test_daily_blank_personal_scope_and_rollover(inventory):
    i = inventory
    initial = read(i)
    assert initial.status_code == 200, initial.text
    blank = initial.json()
    assert blank == {"storeId": i.stores[0], "userId": i.users["manager"], "date": DAY, "walkthrough": "closing", "version": 0, "templateVersion": 1,
                     "template": TEMPLATE, "updatedAt": None, "updatedBy": None, "completedAt": None, "reportId": None, **empty(), "shift": "Closing"}
    assert initial.headers["cache-control"] == "no-store"
    assert len(ITEM_IDS) == len(set(ITEM_IDS)) == 31
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM daily_manager_checklists").fetchone()[0] == 0

    data = payload(i, checkedIds=[ITEM_IDS[0], ITEM_IDS[-1]], notes={**blank["notes"], "handoff": "Tell the opener"},
                   tastings=[{"flavor": "Pistachio", "consistency": "Good", "notes": "Fresh"},
                             *blank["tastings"][1:]])
    saved = write(i, data)
    assert saved.status_code == 200, saved.text
    result = saved.json()
    assert result["version"] == 1 and result["updatedAt"]
    assert result["updatedBy"] == {"userId": i.users["manager"], "displayName": "manager"}
    assert result["notes"]["handoff"] == "Tell the opener"
    assert result["tastings"][0]["flavor"] == "Pistachio"
    owner_blank = read(i, "owner").json()
    assert owner_blank["version"] == 0 and owner_blank["userId"] == i.users["owner"]
    assert owner_blank["checkedIds"] == []
    owner_saved = write(i, payload(i, notes={**empty()["notes"], "handoff": "Owner notes"}), "owner").json()
    assert owner_saved["version"] == 1 and owner_saved["notes"]["handoff"] == "Owner notes"
    assert read(i, "owner").json() == owner_saved
    assert read(i).json() == result
    # A second manager with independent credentials has their own same-day draft.
    from backend.shiftly.identity.primitives import password_hash
    with i.connect() as db:
        uid = db.execute(
            "INSERT INTO account_users(username,display_name,password_salt,password_hash) "
            "VALUES('manager-two','Second manager','test',%s) RETURNING id",
            (password_hash("inventory-password", "test"),),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO account_store_memberships(user_id,store_id,business_id,role) "
            "VALUES(%s,%s,%s,'manager')", (uid, i.stores[0], i.companies[0]),
        )
    i.tokens["manager-two"] = i.accounts.login(
        "first", "manager-two", "inventory-password", client_key="manager-two"
    ).token
    second_manager = read(i, "manager-two").json()
    assert second_manager["version"] == 0 and second_manager["userId"] == uid
    second_manager_saved = write(i, payload(i, notes={**empty()["notes"], "handoff": "Second notes"}), "manager-two").json()
    assert second_manager_saved["version"] == 1 and read(i, "manager-two").json() == second_manager_saved
    assert read(i).json() == result
    assert read(i, headers={"Authorization": f"Bearer {i.second}"}).json()["version"] == 0
    assert read(i, "foreign").json()["version"] == 0
    next_day = read(i, day="2026-11-29").json()
    assert next_day["version"] == 0 and next_day["checkedIds"] == []
    changed = write(i, payload(i, version=1)).json()
    assert changed["checkedIds"] == [] and changed["version"] == 2
    assert changed["updatedBy"]["userId"] == i.users["manager"]
    assert read(i, "owner").json() == owner_saved
    assert read(i, day="2026-11-29").json()["version"] == 0
    assert read(i).json() == changed
    # Successful writes to another day or store leave the original intact.
    next_saved = write(i, payload(i, date="2026-11-29")).json()
    assert next_saved["version"] == 1 and next_saved["shift"] == "Closing"
    second_saved = i.client.post(PATH, headers={"Authorization": f"Bearer {i.second}"},
                                 json=payload(i, expectedStoreId=i.stores[1]))
    assert second_saved.status_code == 200
    assert second_saved.json()["storeId"] == i.stores[1]
    assert read(i).json() == changed
    assert read(i, day="2026-11-29").json() == next_saved
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM daily_manager_checklists").fetchone()[0] == 5
        assert db.execute("SELECT count(*) FROM inventory_stock_movements").fetchone()[0] == 0


def test_replay_stale_store_and_revocation(inventory):
    i = inventory
    first = payload(i, checkedIds=[ITEM_IDS[0]])
    committed = write(i, first)
    assert committed.status_code == 200, committed.text
    newer = write(i, payload(i, version=1, checkedIds=[ITEM_IDS[1]]))
    assert newer.status_code == 200, newer.text
    # Replay returns the original response, never another mutation.
    assert write(i, first).json() == committed.json()
    assert read(i).json() == newer.json()
    assert write(i, {**first, "notes": {**empty()["notes"], "handoff": "Changed"}}).status_code == 409
    stale = write(i, payload(i, version=1))
    assert stale.status_code == 409 and stale.json()["errorCode"] == "stale_record"
    wrong = i.client.post(PATH, headers={"Authorization": f"Bearer {i.second}"}, json=first)
    assert wrong.status_code == 409 and wrong.json()["errorCode"] == "store_context_changed"
    with i.connect() as db:
        db.execute("UPDATE account_store_memberships SET role='crew' WHERE user_id=%s", (i.users["manager"],))
    revoked = write(i, first)
    assert revoked.status_code == 403
    assert revoked.json()["errorCode"] == "permission_denied"
    assert read(i).status_code == 403
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM daily_manager_checklist_requests").fetchone()[0] == 2


def test_checklists_require_native_named_manager_or_owner(inventory):
    i = inventory
    for role in ("crew", "noinventory", "delegate"):
        assert read(i, role).status_code == 403
        assert write(i, payload(i), role).status_code == 403
    for headers in ({}, {"Cookie": "shiftly_account_session=legacy"},
                    {"Authorization": "Bearer bad"},
                    {**auth(i, "manager"), "Cookie": "shiftly_account_session="}):
        assert read(i, headers=headers).status_code == 401
    assert i.client.post(PATH, headers={**auth(i, "manager"), "Origin": "https://other.example"},
                         json=payload(i)).status_code == 403


def test_strict_body_validation(inventory):
    i = inventory
    invalid_changes = [
        {"date": "2026-2-01"},
        {"date": "2026-02-29"},
        {"date": "2026-11-28T06:00:00"},
        {"version": False},
        {"version": -1},
        {"version": 2**63},
        {"expectedStoreId": True},
        {"requestId": "invalid"},
        {"checkedIds": ["not-an-item"]},
        {"checkedIds": [ITEM_IDS[0], ITEM_IDS[0]]},
        {"checkedIds": [None]},
        {"shift": "Attempted override"},
        {"walkthrough": "unknown"},
        {"notes": {}},
        {"notes": {**empty()["notes"], "handoff": "x"*2001}},
        {"notes": {**empty()["notes"], "handoff": None}},
        {"notes": {**empty()["notes"], "extra": ""}},
        {"tastings": []},
        {"tastings": [*empty()["tastings"], empty()["tastings"][0]]},
        {"tastings": [{"flavor": "x"*121, "consistency": "", "notes": ""}, *empty()["tastings"][1:]]},
        {"tastings": [{"flavor": "", "consistency": "x"*301, "notes": ""}, *empty()["tastings"][1:]]},
        {"tastings": [{"flavor": "", "consistency": "", "notes": "x"*601}, *empty()["tastings"][1:]]},
        {"unexpected": True},
    ]
    for changes in invalid_changes:
        result = write(i, payload(i, **changes))
        assert result.status_code == 400, (changes, result.text)
        assert result.json()["errorCode"] == "validation_failed"
    assert read(i).json()["version"] == 0
    assert read(i, day="2026-02-29").status_code == 400
    valid = payload(i, checkedIds=list(ITEM_IDS),
                    notes={key: "🌿"*2000 for key in NOTE_IDS},
                    tastings=[{"flavor": "x"*120, "consistency": "x"*300, "notes": "x"*600} for _ in range(3)])
    maximum = write(i, valid)
    assert maximum.status_code == 200, maximum.text
    assert maximum.json()["notes"] == valid["notes"]


def test_atomic_concurrent_replacements_and_creation(inventory):
    i = inventory
    service = i.client.app.state.context.services.checklists
    def save(name, fields):
        from backend.shiftly.identity.contracts import IdentityError
        try:
            return service.save(i.tokens[name], fields)
        except IdentityError as exc:
            return exc.reason

    for version in (0, 1):
        inputs = [("manager", payload(i, version=version, checkedIds=[ITEM_IDS[0]])),
                  ("manager", payload(i, version=version, checkedIds=[ITEM_IDS[1]]))]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda pair: save(*pair), inputs))
        assert results.count("stale_record") == 1
        winner = next(result for result in results if isinstance(result, dict))
        assert winner["version"] == version + 1
        assert read(i).json() == winner

    request = payload(i, version=2, checkedIds=[ITEM_IDS[2]])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: save("manager", request), range(2)))
    assert results[0] == results[1] == read(i).json()
    assert results[0]["version"] == 3


def test_upgrade_from_034_preserves_existing_store_and_repeats(empty_database, tmp_path):
    before = tmp_path / "before-checklists"
    before.mkdir()
    for migration in MIGRATIONS.glob("*.sql"):
        if migration.name < "035_":
            shutil.copy2(migration, before / migration.name)

    connect = lambda: psycopg.connect(empty_database)
    migrate(connect, directory=before)
    with connect() as db:
        company = db.execute("INSERT INTO businesses(name) VALUES('Existing business') RETURNING id").fetchone()[0]
        store = db.execute(
            "INSERT INTO stores(name,access_code_hash,business_id) VALUES('Existing store','existing',%s) RETURNING id",
            (company,),
        ).fetchone()[0]
    assert "035_daily_manager_checklists.sql" in migrate(connect)
    assert migrate(connect) == []
    with connect() as db:
        assert db.execute("SELECT name,business_id FROM stores WHERE id=%s", (store,)).fetchone() == (
            "Existing store", company
        )
        assert db.execute("SELECT count(*) FROM daily_manager_checklists").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM daily_manager_checklist_requests").fetchone()[0] == 0


def test_native_checklist_toggle_serialization_against_real_backend(inventory):
    """Exercise the production TS boundary, not a hand-written test payload."""
    i = inventory
    initial = read(i).json()
    assert initial["version"] == 0
    # The Node subprocess calls the real native helpers. Its only mocked
    # dependency is the transport: forward each request to the real API via
    # TestClient and return the API's actual JSON response to saveChecklist.
    script = r"""
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { parseChecklist, toggled, prepareMutation, saveChecklist } from './src/checklists/api.ts';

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
const start = await receive();
const initial = parseChecklist(start, start.storeId, start.date, start.userId, start.walkthrough);
const item = initial.template.sections[0].items[0].id;
// Match DailyChecklistScreen: a full Checklist (not just ChecklistFields)
// is supplied to toggled, then to prepareMutation and saveChecklist.
const complete = prepareMutation(initial, toggled(initial, item));
const completed = await saveChecklist(request, complete, initial.userId);
assert.deepEqual(completed.checkedIds, [item]);
assert.equal(completed.version, 1);
const replay = await saveChecklist(request, complete, initial.userId);
assert.deepEqual(replay, completed);

// Re-read a record containing genuine saved note/shift/tasting data, then
// undo the check without losing any of those fields or leaking metadata.
const withDetails = await receive();
const current = parseChecklist(withDetails, initial.storeId, initial.date, initial.userId, initial.walkthrough);
const undo = prepareMutation(current, toggled(current, item));
const undone = await saveChecklist(request, undo, initial.userId);
assert.deepEqual(undone.checkedIds, []);
assert.equal(undone.version, current.version + 1);
assert.equal(undone.shift, current.shift);
assert.deepEqual(undone.notes, current.notes);
assert.deepEqual(undone.tastings, current.tastings);
assert.deepEqual(await saveChecklist(request, undo, initial.userId), undone);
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
            assert selector.select(timeout=30), "Native checklist helper did not respond."
            line = process.stdout.readline()
            assert line, process.stderr.read()
            return json.loads(line)

        def forward():
            event = receive()
            assert event["path"] == "/checklists/daily"
            options = event["options"]
            assert options["method"] == "POST"
            assert options["expectedActor"] == {"userId": i.users["manager"], "storeId": i.stores[0]}
            body = options["body"]
            assert set(body) == {"checkedIds", "notes", "tastings",
                                 "expectedStoreId", "date", "walkthrough", "version", "requestId"}
            result = write(i, body)
            assert result.status_code == 200, result.text
            response = result.json()
            send(response)
            return body, response

        try:
            send(initial)
            first_body, first = forward()
            retry_body, replay = forward()
            assert retry_body == first_body and replay == first
            assert first["checkedIds"] == [ITEM_IDS[0]]
            assert first["version"] == 1
            assert read(i).json() == first
            notes = {**first["notes"], "handoff": "Confirm freezer temperature"}
            tastings = [{"flavor": "Pistachio", "consistency": "Smooth", "notes": "Fresh"},
                        *first["tastings"][1:]]
            details = write(i, payload(i, version=1, checkedIds=first["checkedIds"],
                                       notes=notes, tastings=tastings))
            assert details.status_code == 200, details.text
            send(details.json())
            undo_body, undone = forward()
            undo_retry_body, undone_replay = forward()
            assert undo_retry_body == undo_body and undone_replay == undone
            assert undo_body["requestId"] != first_body["requestId"]
            assert undone["version"] == 3 and undone["checkedIds"] == []
            assert undone["shift"] == "Closing"
            assert undone["notes"] == notes and undone["tastings"] == tastings
            assert read(i).json() == undone
            assert read(i, "owner").json()["version"] == 0
            assert read(i, "foreign").json()["version"] == 0
            assert read(i, headers={"Authorization": f"Bearer {i.second}"}).json()["version"] == 0
            assert read(i, day="2026-11-29").json()["version"] == 0
            assert receive() == {"done": True}
            process.stdin.close()
            assert process.wait(timeout=30) == 0, process.stderr.read()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
