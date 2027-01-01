CREATE TABLE IF NOT EXISTS plans(
 id TEXT PRIMARY KEY,name TEXT NOT NULL,image TEXT NOT NULL,amount BIGINT NOT NULL,total BIGINT NOT NULL,
 days INTEGER NOT NULL,daily BIGINT NOT NULL,distribution TEXT NOT NULL,cap INTEGER NOT NULL,
 position INTEGER NOT NULL,status TEXT NOT NULL,revision TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activations(
 id TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),plan TEXT NOT NULL REFERENCES plans(id),
 snapshot TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL,started TEXT,ends TEXT,
 reviewer TEXT REFERENCES users(id),reviewed TEXT,reason TEXT,processed INTEGER NOT NULL DEFAULT 0,nonce TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS activation_owner ON activations(uid,plan,status);
CREATE INDEX IF NOT EXISTS activation_queue ON activations(status,started);
CREATE TABLE IF NOT EXISTS simulated_credits(
 id TEXT PRIMARY KEY,activation TEXT NOT NULL REFERENCES activations(id),day INTEGER NOT NULL,
 due TEXT NOT NULL,amount BIGINT NOT NULL CHECK(amount>0),created TEXT NOT NULL,UNIQUE(activation,day));
CREATE TABLE IF NOT EXISTS settlements(
 entity TEXT PRIMARY KEY,tx TEXT NOT NULL REFERENCES payment_transactions(id),kind TEXT NOT NULL,
 amount BIGINT NOT NULL,fee BIGINT NOT NULL,tax BIGINT NOT NULL,net BIGINT NOT NULL,
 status TEXT NOT NULL,settled_at TEXT,batch TEXT,utr TEXT,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS referral_reviews(
 order_id TEXT PRIMARY KEY REFERENCES orders(id),reason TEXT NOT NULL,reviewer TEXT REFERENCES users(id),created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS payout_jobs(
 id TEXT PRIMARY KEY REFERENCES withdrawals(id),fund TEXT NOT NULL,created TEXT NOT NULL,attempted TEXT);
CREATE TABLE IF NOT EXISTS withdrawal_decisions(
 id TEXT PRIMARY KEY REFERENCES withdrawals(id),reason TEXT NOT NULL,reviewer TEXT REFERENCES users(id),created TEXT NOT NULL);
