-- Assign all earlier rows to the reserved legacy daily walkthrough without
-- rewriting any completed snapshot or committed replay response.
ALTER TABLE daily_manager_checklists
    ADD COLUMN walkthrough TEXT NOT NULL DEFAULT 'daily'
        CHECK (walkthrough IN ('daily','opening','midday','closing'));
ALTER TABLE daily_manager_checklist_requests
    ADD COLUMN walkthrough TEXT NOT NULL DEFAULT 'daily'
        CHECK (walkthrough IN ('daily','opening','midday','closing'));

-- Drop the old daily scoped FK before its referenced uniqueness constraints.
-- PostgreSQL automatically named these constraints in migration 035; look up
-- their actual names (the long generated names may be truncated).
DO $$
DECLARE constraint_name TEXT;
BEGIN
    SELECT conname INTO STRICT constraint_name FROM pg_constraint
      WHERE conrelid='daily_manager_checklist_requests'::regclass
        AND confrelid='daily_manager_checklists'::regclass AND contype='f';
    EXECUTE format('ALTER TABLE daily_manager_checklist_requests DROP CONSTRAINT %I', constraint_name);

    SELECT conname INTO STRICT constraint_name FROM pg_constraint
      WHERE conrelid='daily_manager_checklists'::regclass AND contype='u'
        AND conkey=ARRAY[
            (SELECT attnum FROM pg_attribute WHERE attrelid='daily_manager_checklists'::regclass AND attname='business_id'),
            (SELECT attnum FROM pg_attribute WHERE attrelid='daily_manager_checklists'::regclass AND attname='store_id'),
            (SELECT attnum FROM pg_attribute WHERE attrelid='daily_manager_checklists'::regclass AND attname='user_id'),
            (SELECT attnum FROM pg_attribute WHERE attrelid='daily_manager_checklists'::regclass AND attname='checklist_date')
        ]::smallint[];
    EXECUTE format('ALTER TABLE daily_manager_checklists DROP CONSTRAINT %I', constraint_name);
END $$;
ALTER TABLE daily_manager_checklists DROP CONSTRAINT daily_manager_checklists_pkey;
ALTER TABLE daily_manager_checklists
    ADD PRIMARY KEY (store_id,user_id,checklist_date,walkthrough),
    ADD CONSTRAINT manager_checklist_walkthrough_scope UNIQUE (business_id,store_id,user_id,checklist_date,walkthrough);
ALTER TABLE daily_manager_checklist_requests
    ADD CONSTRAINT manager_checklist_request_walkthrough_fk
        FOREIGN KEY (business_id,store_id,actor_user_id,checklist_date,walkthrough)
        REFERENCES daily_manager_checklists(business_id,store_id,user_id,checklist_date,walkthrough);
ALTER TABLE daily_manager_checklists ALTER COLUMN walkthrough DROP DEFAULT;
ALTER TABLE daily_manager_checklist_requests ALTER COLUMN walkthrough DROP DEFAULT;

-- Legacy rows remain editable until completed but cannot be newly created
-- nor retargeted to a different walkthrough.
CREATE FUNCTION daily_manager_checklist_walkthrough_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' AND NEW.walkthrough='daily' THEN
        RAISE EXCEPTION 'Legacy daily walkthroughs cannot be created' USING ERRCODE='23514';
    ELSIF TG_OP='UPDATE' AND OLD.walkthrough IS DISTINCT FROM NEW.walkthrough THEN
        RAISE EXCEPTION 'Checklist walkthrough cannot be changed' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER daily_manager_checklist_walkthrough_identity_guard
    BEFORE INSERT OR UPDATE ON daily_manager_checklists
    FOR EACH ROW EXECUTE FUNCTION daily_manager_checklist_walkthrough_guard();

DROP INDEX daily_manager_checklist_report_inbox;
CREATE INDEX daily_manager_checklist_report_inbox
    ON daily_manager_checklists (business_id,store_id,checklist_date DESC,completed_at DESC,report_id DESC)
    WHERE completed_at IS NOT NULL;
