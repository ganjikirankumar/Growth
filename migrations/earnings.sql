CREATE TABLE IF NOT EXISTS sale_earnings(
 sale TEXT PRIMARY KEY REFERENCES hosted_sales(ref),uid TEXT NOT NULL REFERENCES users(id),
 amount BIGINT NOT NULL CHECK(amount>0),reviewer TEXT NOT NULL REFERENCES users(id),created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cash_requests(
 id TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),amount BIGINT NOT NULL CHECK(amount>0),
 destination TEXT NOT NULL REFERENCES verification_requests(id),status TEXT NOT NULL CHECK(status IN ('Pending','Under review','Approved','Paid','Rejected')),
 reviewer TEXT REFERENCES users(id),reference TEXT UNIQUE,reason TEXT,created TEXT NOT NULL,updated TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS cash_one_open ON cash_requests(uid) WHERE status IN ('Pending','Under review','Approved');
CREATE INDEX IF NOT EXISTS cash_member ON cash_requests(uid,created);
CREATE INDEX IF NOT EXISTS earning_member ON sale_earnings(uid);
