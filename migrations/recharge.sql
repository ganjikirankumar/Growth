CREATE TABLE IF NOT EXISTS purchase_recharges(
 ref TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),provider_order TEXT UNIQUE NOT NULL,
 amount BIGINT NOT NULL CHECK(amount BETWEEN 10000 AND 5000000),payment TEXT UNIQUE,method TEXT,
 state TEXT NOT NULL CHECK(state IN ('Awaiting payment','Failed','Pending approval','Approved','Refund required','Refunded','Partial refund')),
 refunded BIGINT NOT NULL DEFAULT 0 CHECK(refunded>=0 AND refunded<=amount),reviewer TEXT REFERENCES users(id),
 reason TEXT,created TEXT NOT NULL,updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recharge_user ON purchase_recharges(uid,created);
CREATE TABLE IF NOT EXISTS purchase_credit_entries(
 ref TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),amount BIGINT NOT NULL CHECK(amount<>0),
 kind TEXT NOT NULL CHECK(kind IN ('Approval','Refund','Purchase','Return')),created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS credit_user ON purchase_credit_entries(uid);