"""Personal Opening/Midday/Closing walkthrough scope and migration history."""
from datetime import date, timedelta
from pathlib import Path
import shutil
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.types.json import Jsonb
import pytest

from backend.shiftly.app import create_app
from backend.shiftly.checklists import validation
from backend.shiftly.identity.primitives import hash_store_code, password_hash
from backend.shiftly.runtime.migrate import MIGRATIONS, migrate
from config import Settings
from test_checklists import DAY, PATH, auth, payload, read, write
from test_checklist_reports import COMPLETE, REPORTS, completion, finish, inbox

DAY_PATH = "/api/mobile/checklists/day"


def status(i, name="manager", day=DAY, headers=None):
    response = i.client.get(DAY_PATH, headers=headers or auth(i, name), params={"date": day})
    assert response.status_code == 200, response.text
    data = response.json()
    return {row["walkthrough"]: row for row in data["walkthroughs"]}


def test_walkthroughs_complete_independently_and_personally(inventory):
    i = inventory
    labels = validation.WALKTHROUGHS
    assert set(status(i)) == set(labels)
    assert all(row == {"walkthrough": kind, "version": 0, "checkedCount": 0, "totalCount": 31,
                       "completedAt": None, "reportId": None} for kind, row in status(i).items())
    for kind, label in labels.items():
        blank = read(i, walkthrough=kind).json()
        assert blank["version"] == 0 and blank["walkthrough"] == kind and blank["shift"] == label
    assert read(i, walkthrough="daily").status_code == 404
    assert write(i, payload(i, walkthrough="daily")).status_code == 404
    assert finish(i, completion(i, walkthrough="daily", version=0)).status_code == 404
    assert i.client.get(PATH, headers=auth(i, "manager"), params={"date": DAY}).status_code == 400
    assert i.client.get(PATH, headers=auth(i, "manager"), params={"date": DAY, "walkthrough": "Opening"}).status_code == 400
    missing = payload(i)
    missing.pop("walkthrough")
    assert write(i, missing).status_code == 400
    assert write(i, payload(i, walkthrough="opening", shift="Late")).status_code == 400
    assert i.client.get(DAY_PATH, headers=auth(i, "crew"), params={"date": DAY}).status_code == 403

    results = {}
    for kind in labels:
        data = payload(i, walkthrough=kind, checkedIds=list(validation.ITEM_IDS),
                       notes={**validation.empty()["notes"], "handoff": f"{kind} notes"})
        saved = write(i, data)
        assert saved.status_code == 200, saved.text
        assert saved.json()["walkthrough"] == kind and saved.json()["shift"] == labels[kind]
        assert saved.json()["version"] == 1
        current = status(i)
        assert current[kind]["version"] == 1 and current[kind]["checkedCount"] == 31
        other = next(name for name in labels if name != kind)
        assert write(i, {**data, "walkthrough": other}).json()["errorCode"] == "state_conflict"
        req = completion(i, walkthrough=kind)
        completed = finish(i, req)
        assert completed.status_code == 200, completed.text
        results[kind] = completed.json()
        assert finish(i, req).json() == results[kind]
        assert finish(i, {**req, "walkthrough": other}).json()["errorCode"] == "state_conflict"
        assert write(i, payload(i, walkthrough=kind, version=2)).status_code == 409
        for prior, result in results.items():
            assert read(i, walkthrough=prior).json() == result
            assert status(i)[prior]["reportId"] == result["reportId"]
        assert all(row["version"] == 0 for row in status(i, "owner").values())
        assert all(row["version"] == 0 for row in status(i, "foreign").values())
        assert all(row["version"] == 0 for row in status(i, headers={"Authorization": f"Bearer {i.second}"}).values())
        assert all(row["version"] == 0 for row in status(i, day="2026-11-29").values())
    assert len({result["reportId"] for result in results.values()}) == 3
    items = inbox(i, "owner").json()["items"]
    assert {item["walkthrough"] for item in items} == set(labels)
    assert len(items) == 3 and {item["date"] for item in items} == {DAY}


def test_reports_date_first_and_cursor_with_same_day(inventory):
    i = inventory
    service = i.client.app.state.context.services.checklists
    # Complete descending checklist dates; completion time then conflicts with
    # the expected date-first order. Include same-date records across the page.
    for offset in range(17, -1, -1):
        day = (date.fromisoformat(DAY) + timedelta(days=offset)).isoformat()
        for kind in validation.WALKTHROUGHS:
            saved = service.save(i.tokens["manager"], payload(i, date=day, walkthrough=kind,
                                                              checkedIds=list(validation.ITEM_IDS)))
            service.complete(i.tokens["manager"], completion(i, date=day, walkthrough=kind, version=saved["version"]))
    page = inbox(i).json()
    assert len(page["items"]) == 50 and page["nextCursor"]
    tail = inbox(i, cursor=page["nextCursor"]).json()
    assert len(tail["items"]) == 4 and tail["nextCursor"] is None
    items = page["items"] + tail["items"]
    assert len({item["id"] for item in items}) == 54
    assert items == sorted(items, key=lambda row: (row["date"], row["completedAt"], row["id"]), reverse=True)
    assert page["items"][-1]["date"] == tail["items"][0]["date"]


def test_037_upgrade_preserves_legacy_drafts_completed_snapshots_and_replays(empty_database, tmp_path):
    before = tmp_path / "before-walkthroughs"
    before.mkdir()
    for migration in MIGRATIONS.glob("*.sql"):
        if migration.name < "037_":
            shutil.copy2(migration, before / migration.name)
    connect = lambda: psycopg.connect(empty_database)
    migrate(connect, directory=before)
    app = None
    later = "2026-11-29"
    request_id, report_id, complete_id = str(uuid4()), str(uuid4()), str(uuid4())
    with connect() as db:
        business = db.execute("INSERT INTO businesses(name) VALUES('Example') RETURNING id").fetchone()[0]
        store = db.execute("INSERT INTO stores(name,access_code_hash,business_id,accounts_enabled) VALUES('Store',%s,%s,true) RETURNING id",
                           (hash_store_code("store"), business)).fetchone()[0]
        user = db.execute("INSERT INTO account_users(username,display_name,password_hash,password_salt) VALUES('manager','Manager',%s,'salt') RETURNING id",
                          (password_hash("inventory-password", "salt"),)).fetchone()[0]
        db.execute("INSERT INTO account_store_memberships(user_id,store_id,business_id,role) VALUES(%s,%s,%s,'manager')",
                   (user, store, business))
        timestamp = db.execute("SELECT clock_timestamp()").fetchone()[0]
        first_draft = {**validation.empty(), "shift": "Historic first shift", "checkedIds": [validation.ITEM_IDS[0]]}
        current_draft = {**first_draft, "shift": "Latest legacy shift"}
        def result(day, version, draft):
            return {"storeId": store, "userId": user, "date": day, "version": version, "templateVersion": 1,
                    "template": validation.TEMPLATE, "updatedAt": timestamp.isoformat(),
                    "updatedBy": {"userId": user, "displayName": "Manager"}, **draft,
                    "completedAt": None, "reportId": None}
        db.execute("""INSERT INTO daily_manager_checklists
            (business_id,store_id,user_id,checklist_date,version,template_version,draft,updated_by,updated_by_name,updated_at)
            VALUES(%s,%s,%s,%s,2,1,%s,%s,'Manager',%s)""", (business,store,user,DAY,Jsonb(current_draft),user,timestamp))
        first_result = result(DAY, 1, first_draft)
        first_fingerprint = validation.fingerprint("save", store, DAY, 0, first_draft)
        db.execute("""INSERT INTO daily_manager_checklist_requests
            (business_id,store_id,checklist_date,actor_user_id,request_id,fingerprint,result)
            VALUES(%s,%s,%s,%s,%s,%s,%s)""", (business,store,DAY,user,request_id,first_fingerprint,Jsonb(first_result)))
        finished_draft = {**validation.empty(), "shift": "Historic completed shift", "checkedIds": list(validation.ITEM_IDS)}
        finished = {**result(later, 2, finished_draft), "completedAt": timestamp.isoformat(), "reportId": report_id}
        db.execute("""INSERT INTO daily_manager_checklists
            (business_id,store_id,user_id,checklist_date,version,template_version,draft,updated_by,updated_by_name,updated_at,completed_at,report_id,report_snapshot)
            VALUES(%s,%s,%s,%s,2,1,%s,%s,'Manager',%s,%s,%s,%s)""",
            (business,store,user,later,Jsonb(finished_draft),user,timestamp,timestamp,report_id,Jsonb(finished)))
        db.execute("""INSERT INTO daily_manager_checklist_requests
            (business_id,store_id,checklist_date,actor_user_id,request_id,fingerprint,result)
            VALUES(%s,%s,%s,%s,%s,%s,%s)""",
            (business,store,later,user,complete_id,validation.fingerprint("complete",store,later,1),Jsonb(finished)))
        old_daily = db.execute("SELECT * FROM daily_manager_checklists ORDER BY checklist_date").fetchall()
        old_replay = db.execute("SELECT * FROM daily_manager_checklist_requests ORDER BY checklist_date").fetchall()
    assert migrate(connect) == ["037_checklist_walkthroughs.sql"]
    assert migrate(connect) == []
    with connect() as db:
        assert db.execute("SELECT * FROM daily_manager_checklists ORDER BY checklist_date").fetchall() == [(*row,"daily") for row in old_daily]
        assert db.execute("SELECT * FROM daily_manager_checklist_requests ORDER BY checklist_date").fetchall() == [(*row,"daily") for row in old_replay]
    app = create_app(settings=Settings(database_url=empty_database, secure_cookies=False),
                     connection_factory=connect, provider=lambda *_: {"status": "accepted"})
    token = app.state.context.services.accounts.login("store","manager","inventory-password",client_key="legacy-037").token
    headers = {"Authorization": f"Bearer {token}"}
    def context(day, version, request_id, kind="daily"):
        return {"expectedStoreId": store, "date": day, "version": version, "requestId": request_id, "walkthrough": kind}
    def fields(draft):
        return {key: value for key,value in draft.items() if key != "shift"}
    with TestClient(app) as client:
        statuses = client.get(DAY_PATH,headers=headers,params={"date": DAY}).json()["walkthroughs"]
        assert {row["walkthrough"] for row in statuses} == {*validation.WALKTHROUGHS,"daily"}
        legacy = client.get(PATH,headers=headers,params={"date": DAY,"walkthrough":"daily"}).json()
        assert legacy["version"] == 2 and legacy["shift"] == current_draft["shift"]
        # Old committed save retries replay original shift even after a later
        # pre037 edit changed the currently stored legacy shift.
        replay = client.post(PATH,headers=headers,json={**fields(first_draft),**context(DAY,0,request_id)})
        assert replay.status_code == 200, replay.text
        assert replay.json() == {**first_result,"walkthrough":"daily"}
        assert client.get(PATH,headers=headers,params={"date": DAY,"walkthrough":"daily"}).json() == legacy
        complete_replay = client.post(COMPLETE,headers=headers,json=context(later,1,complete_id))
        assert complete_replay.json() == {**finished,"walkthrough":"daily"}
        assert client.get(f"{REPORTS}/{report_id}",headers=headers).json() == complete_replay.json()
        assert client.get(REPORTS,headers=headers).json()["items"][0]["walkthrough"] == "daily"
        with connect() as db:
            assert db.execute("SELECT report_snapshot FROM daily_manager_checklists WHERE report_id=%s",(report_id,)).fetchone()[0] == finished
        # Legacy active draft remains editable, keeps display text and can be
        # completed without affecting the immutable previous-day report.
        all_checked = {**fields(current_draft),"checkedIds":list(validation.ITEM_IDS)}
        saved = client.post(PATH,headers=headers,json={**all_checked,**context(DAY,2,str(uuid4()))})
        assert saved.status_code == 200, saved.text
        assert saved.json()["shift"] == current_draft["shift"]
        completed = client.post(COMPLETE,headers=headers,json=context(DAY,3,str(uuid4())))
        assert completed.status_code == 200, completed.text
        assert completed.json()["walkthrough"] == "daily" and completed.json()["shift"] == current_draft["shift"]
        assert client.get(f"{REPORTS}/{report_id}",headers=headers).json() == {**finished,"walkthrough":"daily"}
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect() as db:
            db.execute("UPDATE daily_manager_checklists SET draft='{}'::jsonb WHERE report_id=%s",(report_id,))
