CREATE TABLE IF NOT EXISTS guide_orders (
 ref TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id), created TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','paid','refunded')),
 payment TEXT UNIQUE, amount INTEGER NOT NULL CHECK(amount=19900), updated TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS guide_active_user ON guide_orders(uid) WHERE state IN ('pending','paid');
CREATE TABLE IF NOT EXISTS guide_events (
 event_id TEXT PRIMARY KEY, payment TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL,
 outcome TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS guide_events_payment ON guide_events(payment);
