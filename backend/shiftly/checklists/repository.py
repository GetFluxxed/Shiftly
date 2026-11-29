"""SQL for the daily checklist; the caller owns the transaction."""
from psycopg.types.json import Jsonb


class ChecklistRepository:
    def lock_store(self, connection, actor):
        # Stable row exists even before the first daily checklist; protects both
        # create and edit, including request replay across different dates.
        connection.execute(
            "SELECT id FROM stores WHERE id=%s AND business_id=%s FOR UPDATE",
            (actor.store_id, actor.business_id),
        ).fetchone()

    def daily(self, connection, actor, day, kind):
        return connection.execute(
            """SELECT version, template_version, draft, updated_at, updated_by, updated_by_name, completed_at, report_id, report_snapshot
               FROM daily_manager_checklists WHERE business_id=%s AND store_id=%s AND user_id=%s AND checklist_date=%s AND walkthrough=%s""",
            (actor.business_id, actor.store_id, actor.user_id, day, kind),
        ).fetchone()

    def day_status(self, connection, actor, day):
        return connection.execute(
            """SELECT walkthrough, version, jsonb_array_length(draft->'checkedIds'),
                      completed_at, report_id, report_snapshot
               FROM daily_manager_checklists
               WHERE business_id=%s AND store_id=%s AND user_id=%s AND checklist_date=%s""",
            (actor.business_id, actor.store_id, actor.user_id, day),
        ).fetchall()

    def replay(self, connection, actor, request_id):
        return connection.execute(
            """SELECT fingerprint, result, walkthrough FROM daily_manager_checklist_requests
               WHERE business_id=%s AND store_id=%s AND actor_user_id=%s AND request_id=%s""",
            (actor.business_id, actor.store_id, actor.user_id, request_id),
        ).fetchone()

    def replace(self, connection, actor, day, kind, expected, template_version, draft):
        if expected == 0:
            return connection.execute(
                """INSERT INTO daily_manager_checklists
                   (business_id, store_id, user_id, checklist_date, walkthrough, version, template_version, draft, updated_by, updated_by_name)
                   VALUES (%s,%s,%s,%s,%s,1,%s,%s,%s,%s)
                   ON CONFLICT (store_id, user_id, checklist_date, walkthrough) DO NOTHING
                   RETURNING version, template_version, draft, updated_at, updated_by, updated_by_name, completed_at, report_id, report_snapshot""",
                (actor.business_id, actor.store_id, actor.user_id, day, kind, template_version, Jsonb(draft),
                 actor.user_id, actor.display_name),
            ).fetchone()
        return connection.execute(
            """UPDATE daily_manager_checklists
               SET version=version+1, template_version=%s, draft=%s,
                   updated_at=clock_timestamp(), updated_by=%s, updated_by_name=%s
               WHERE business_id=%s AND store_id=%s AND user_id=%s AND checklist_date=%s AND walkthrough=%s AND version=%s AND completed_at IS NULL
               RETURNING version, template_version, draft, updated_at, updated_by, updated_by_name, completed_at, report_id, report_snapshot""",
            (template_version, Jsonb(draft), actor.user_id, actor.display_name,
             actor.business_id, actor.store_id, actor.user_id, day, kind, expected),
        ).fetchone()

    def record(self, connection, actor, day, kind, request_id, fingerprint, result):
        connection.execute(
            """INSERT INTO daily_manager_checklist_requests
               (business_id, store_id, checklist_date, walkthrough, actor_user_id, request_id, fingerprint, result)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (actor.business_id, actor.store_id, day, kind, actor.user_id, request_id, fingerprint, Jsonb(result)),
        )


    def complete(self, connection, actor, day, kind, expected, report_id, timestamp, snapshot):
        return connection.execute(
            """UPDATE daily_manager_checklists
               SET version=version+1, updated_at=%s, updated_by=%s, updated_by_name=%s,
                   completed_at=%s, report_id=%s, report_snapshot=%s
               WHERE business_id=%s AND store_id=%s AND user_id=%s AND checklist_date=%s
                 AND walkthrough=%s AND version=%s AND completed_at IS NULL
               RETURNING report_snapshot""",
            (timestamp, actor.user_id, actor.display_name, timestamp, report_id, Jsonb(snapshot),
             actor.business_id, actor.store_id, actor.user_id, day, kind, expected),
        ).fetchone()

    def report_page(self, connection, actor, cursor):
        where = "business_id=%s AND store_id=%s AND completed_at IS NOT NULL"
        params = (actor.business_id, actor.store_id)
        if cursor is not None:
            where += " AND (checklist_date, completed_at, report_id) < (%s,%s,%s)"
            params += cursor
        # Project only summary data; don't return note or tasting detail in inbox.
        return connection.execute(
            f"""SELECT report_id, completed_at, user_id, checklist_date, walkthrough,
                       report_snapshot->'updatedBy'->>'displayName',
                       report_snapshot->>'shift',
                       jsonb_array_length(report_snapshot->'checkedIds'),
                       (SELECT COALESCE(sum(jsonb_array_length(section->'items')), 0)
                         FROM jsonb_array_elements(report_snapshot->'template'->'sections') AS section)
                FROM daily_manager_checklists
                WHERE {where}
                ORDER BY checklist_date DESC, completed_at DESC, report_id DESC LIMIT 51""", params,
        ).fetchall()

    def report(self, connection, actor, report_id):
        return connection.execute(
            """SELECT report_snapshot, walkthrough FROM daily_manager_checklists
               WHERE business_id=%s AND store_id=%s AND report_id=%s AND completed_at IS NOT NULL""",
            (actor.business_id, actor.store_id, report_id),
        ).fetchone()
