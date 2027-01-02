CREATE TABLE IF NOT EXISTS credit_snapshots(
 ref TEXT PRIMARY KEY REFERENCES purchase_credit_entries(ref),before_paise BIGINT NOT NULL,after_paise BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS recharge_events(
 event TEXT PRIMARY KEY,ref TEXT NOT NULL REFERENCES purchase_recharges(ref),kind TEXT NOT NULL,
 fee BIGINT,tax BIGINT,created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recharge_events_ref ON recharge_events(ref,kind);
