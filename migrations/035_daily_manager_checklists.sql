-- Personal store/day manager walkthroughs, independent from inventory.
CREATE TABLE daily_manager_checklists (
    business_id BIGINT NOT NULL,
    store_id BIGINT NOT NULL,
    checklist_date DATE NOT NULL,
    user_id BIGINT NOT NULL REFERENCES account_users(id),
    version BIGINT NOT NULL CHECK (version > 0),
    template_version INTEGER NOT NULL CHECK (template_version > 0),
    draft JSONB NOT NULL CHECK (jsonb_typeof(draft) = 'object'),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_by BIGINT NOT NULL REFERENCES account_users(id),
    updated_by_name TEXT NOT NULL,
    CHECK (updated_by = user_id),
    PRIMARY KEY (store_id, user_id, checklist_date),
    UNIQUE (business_id, store_id, user_id, checklist_date),
    FOREIGN KEY (store_id, business_id) REFERENCES stores(id, business_id)
);

CREATE TABLE daily_manager_checklist_requests (
    business_id BIGINT NOT NULL,
    store_id BIGINT NOT NULL,
    checklist_date DATE NOT NULL,
    actor_user_id BIGINT NOT NULL REFERENCES account_users(id),
    request_id UUID NOT NULL,
    fingerprint CHAR(64) NOT NULL,
    result JSONB NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    PRIMARY KEY (business_id, store_id, actor_user_id, request_id),
    FOREIGN KEY (business_id, store_id, actor_user_id, checklist_date)
        REFERENCES daily_manager_checklists(business_id, store_id, user_id, checklist_date)
);
