"""Authenticated daily manager walkthrough and completed report workflows."""
from uuid import uuid4

from backend.shiftly.identity.contracts import IdentityError
from . import validation
from .repository import ChecklistRepository


def conflict(message, reason="state_conflict"):
    raise IdentityError("conflict", message, reason=reason)


def legacy_required(kind, row):
    if kind == "daily" and row is None:
        raise IdentityError("not_found", "This legacy daily walkthrough is unavailable.")


def total_items(template):
    return sum(len(section["items"]) for section in template["sections"])


class ChecklistService:
    def __init__(self, connect, accounts):
        self.connect = connect
        self.accounts = accounts
        self.repository = ChecklistRepository()

    def _actor(self, connection, token, *, expected=None, capability=None):
        if expected is None:
            actor = self.accounts.require(token, capability, connection=connection)
        else:
            actor = self.accounts.require_selected_store(token, capability, connection=connection,
                                                         expected_store_id=expected)
        if actor.business_id is None or actor.role not in {"manager", "owner"}:
            raise IdentityError("forbidden", "Manager or owner access is required.", reason="permission_denied")
        return actor

    def _result(self, actor, day, kind, row):
        legacy_required(kind, row)
        if row is None:
            version, template_version, draft, updated_at, updated_by, name = (
                0, validation.TEMPLATE["version"], validation.empty(), None, None, None
            )
            draft["shift"] = validation.WALKTHROUGHS[kind]
        else:
            version, template_version, draft, updated_at, updated_by, name, _, _, snapshot = row
            if snapshot is not None:
                return {**snapshot, "walkthrough": kind}
        return {
            "storeId": actor.store_id,
            "userId": actor.user_id,
            "date": day.isoformat(),
            "walkthrough": kind,
            "version": version,
            "templateVersion": template_version,
            "template": validation.TEMPLATE,
            **draft,
            "updatedAt": updated_at.isoformat() if updated_at else None,
            "updatedBy": {"userId": updated_by, "displayName": name} if updated_by else None,
            "completedAt": None,
            "reportId": None,
        }

    def _replay(self, connection, actor, kind, request_id, fingerprints, *, legacy_draft=None):
        replay = self.repository.replay(connection, actor, request_id)
        if replay is None:
            return None
        recorded_fingerprint, result, recorded_kind = replay
        if kind == recorded_kind == "daily" and legacy_draft is not None:
            expected_store, day, expected, draft = legacy_draft
            # Before walkthroughs, users could edit shift. A committed older
            # request must still replay even if a later draft changed that text.
            prior_data = {**draft, "shift": result["shift"]}
            fingerprints += [
                validation.fingerprint("save", expected_store, day.isoformat(), expected, prior_data),
                validation.fingerprint(expected_store, day.isoformat(), expected, prior_data),
            ]
        if recorded_kind != kind or recorded_fingerprint not in fingerprints:
            conflict("This request already describes a different checklist change.")
        # Earlier committed responses predate completion or walkthrough metadata.
        return {"completedAt": None, "reportId": None, **result, "walkthrough": kind}

    def day(self, token, requested_date):
        day = validation.day(requested_date)
        with self.connect() as connection:
            actor = self._actor(connection, token)
            total = total_items(validation.TEMPLATE)
            by_kind = {
                kind: {"walkthrough": kind, "version": 0, "checkedCount": 0,
                       "totalCount": total, "completedAt": None, "reportId": None}
                for kind in validation.WALKTHROUGHS
            }
            for kind, version, checked, completed_at, report_id, snapshot in self.repository.day_status(connection, actor, day):
                by_kind[kind] = {
                    "walkthrough": kind, "version": version, "checkedCount": checked,
                    "totalCount": total_items(snapshot["template"]) if snapshot else total,
                    "completedAt": completed_at.isoformat() if completed_at else None,
                    "reportId": str(report_id) if report_id else None,
                }
            return {"storeId": actor.store_id, "userId": actor.user_id,
                    "date": day.isoformat(), "walkthroughs": list(by_kind.values())}

    def daily(self, token, requested_date, requested_kind):
        day = validation.day(requested_date)
        kind = validation.walkthrough(requested_kind)
        with self.connect() as connection:
            actor = self._actor(connection, token)
            return self._result(actor, day, kind, self.repository.daily(connection, actor, day, kind))

    def save(self, token, fields):
        expected_store, day, kind, expected, request_id, draft = validation.submission(fields)
        with self.connect() as connection:
            actor = self._actor(connection, token, expected=expected_store)
            self.repository.lock_store(connection, actor)
            previous = self.repository.daily(connection, actor, day, kind)
            legacy_required(kind, previous)
            draft["shift"] = previous[2]["shift"] if kind == "daily" else validation.WALKTHROUGHS[kind]
            fingerprint = validation.fingerprint("save", expected_store, day.isoformat(), kind, expected, draft)
            replay = self._replay(connection, actor, kind, request_id, [fingerprint],
                                  legacy_draft=(expected_store, day, expected, draft))
            if replay is not None:
                return replay
            if previous is not None and previous[-1] is not None:
                conflict("This checklist is complete and cannot be changed.")
            # Existing legacy rows cannot be recreated; any version zero is stale.
            if kind == "daily" and expected == 0:
                conflict("The checklist has changed. Reload the latest version before saving.", "stale_record")
            row = self.repository.replace(connection, actor, day, kind, expected, validation.TEMPLATE["version"], draft)
            if row is None:
                conflict("The checklist has changed. Reload the latest version before saving.", "stale_record")
            result = self._result(actor, day, kind, row)
            self.repository.record(connection, actor, day, kind, request_id, fingerprint, result)
            return result

    def complete(self, token, fields):
        expected_store, day, kind, expected, request_id = validation.completion(fields)
        fingerprint = validation.fingerprint("complete", expected_store, day.isoformat(), kind, expected)
        fingerprints = [fingerprint]
        if kind == "daily":
            fingerprints.append(validation.fingerprint("complete", expected_store, day.isoformat(), expected))
        with self.connect() as connection:
            actor = self._actor(connection, token, expected=expected_store)
            self.repository.lock_store(connection, actor)
            previous = self.repository.daily(connection, actor, day, kind)
            legacy_required(kind, previous)
            replay = self._replay(connection, actor, kind, request_id, fingerprints)
            if replay is not None:
                return replay
            if previous is not None and previous[-1] is not None:
                conflict("This checklist is already complete.")
            current = self._result(actor, day, kind, previous)
            if current["version"] != expected:
                conflict("The checklist has changed. Reload the latest version before completing it.", "stale_record")
            if set(current["checkedIds"]) != set(validation.ITEM_IDS):
                conflict("Check every item before completing your checklist.")
            if current["templateVersion"] != validation.TEMPLATE["version"]:
                conflict("The checklist template has changed. Reload and save before completing it.", "stale_record")
            report_id = str(uuid4())
            timestamp = connection.execute("SELECT clock_timestamp()").fetchone()[0]
            snapshot = {
                **current, "version": expected + 1, "updatedAt": timestamp.isoformat(),
                "updatedBy": {"userId": actor.user_id, "displayName": actor.display_name},
                "completedAt": timestamp.isoformat(), "reportId": report_id,
            }
            committed = self.repository.complete(connection, actor, day, kind, expected, report_id, timestamp, snapshot)
            if committed is None:
                conflict("The checklist has changed. Reload the latest version before completing it.", "stale_record")
            result = committed[0]
            self.repository.record(connection, actor, day, kind, request_id, fingerprint, result)
            return result

    def reports(self, token, cursor):
        cursor = validation.report_cursor(cursor)
        with self.connect() as connection:
            actor = self._actor(connection, token, capability="reports.view")
            rows = self.repository.report_page(connection, actor, cursor)
            items = [
                {"id": str(report_id), "storeId": actor.store_id, "userId": user_id, "date": day.isoformat(),
                 "walkthrough": kind, "managerName": name, "shift": shift, "completedAt": completed_at.isoformat(),
                 "checkedCount": checked, "totalCount": total}
                for report_id, completed_at, user_id, day, kind, name, shift, checked, total in rows[:50]
            ]
            next_cursor = validation.encode_cursor(rows[49][3], rows[49][1], rows[49][0]) if len(rows) > 50 else None
            return {"items": items, "nextCursor": next_cursor}

    def report(self, token, report_id):
        report_id = validation.uuid(report_id)
        with self.connect() as connection:
            actor = self._actor(connection, token, capability="reports.view")
            row = self.repository.report(connection, actor, report_id)
            if row is None:
                raise IdentityError("not_found", "This completed checklist report is unavailable.")
            return {**row[0], "walkthrough": row[1]}
