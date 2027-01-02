CREATE TABLE IF NOT EXISTS manual_withdrawals (
 id TEXT PRIMARY KEY REFERENCES withdrawals(id),
 operator TEXT NOT NULL REFERENCES users(id),
 environment TEXT NOT NULL CHECK(environment IN ('live','sandbox')),
 started TEXT NOT NULL,
 finished TEXT,
 transfer_ref TEXT UNIQUE
);
