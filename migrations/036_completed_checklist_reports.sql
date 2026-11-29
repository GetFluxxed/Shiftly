-- Complete one personal daily checklist into an immutable store-scoped report.
ALTER TABLE daily_manager_checklists
    ADD COLUMN completed_at TIMESTAMPTZ,
    ADD COLUMN report_id UUID UNIQUE,
    ADD COLUMN report_snapshot JSONB,
    ADD CONSTRAINT daily_manager_checklist_complete_tuple CHECK (
        (completed_at IS NULL AND report_id IS NULL AND report_snapshot IS NULL)
        OR (completed_at IS NOT NULL AND report_id IS NOT NULL
            AND report_snapshot IS NOT NULL AND jsonb_typeof(report_snapshot) = 'object')
    );

CREATE INDEX daily_manager_checklist_report_inbox
    ON daily_manager_checklists (business_id, store_id, completed_at DESC, report_id DESC)
    WHERE completed_at IS NOT NULL;

CREATE FUNCTION daily_manager_checklist_immutable() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.completed_at IS NOT NULL THEN
        RAISE EXCEPTION 'Completed checklist reports cannot be changed' USING ERRCODE='23514';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER daily_manager_checklist_completed_guard
    BEFORE UPDATE OR DELETE ON daily_manager_checklists
    FOR EACH ROW EXECUTE FUNCTION daily_manager_checklist_immutable();
