CREATE TABLE IF NOT EXISTS mobile_accounts (
 uid TEXT PRIMARY KEY REFERENCES users(id),username TEXT NOT NULL,mobile TEXT NOT NULL UNIQUE,
 verified_at TEXT,recovery_digest TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS mobile_username ON mobile_accounts(lower(username));
CREATE INDEX IF NOT EXISTS member_login_time ON login_history(uid,event,created);
CREATE TABLE IF NOT EXISTS recovery_requests (
 id TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),version INTEGER NOT NULL,
 secret_digest TEXT NOT NULL,created TEXT NOT NULL,expires BIGINT NOT NULL,
 status TEXT NOT NULL,reviewer TEXT REFERENCES users(id),reviewed TEXT,review_ref TEXT);
CREATE INDEX IF NOT EXISTS recovery_owner ON recovery_requests(uid,created);
