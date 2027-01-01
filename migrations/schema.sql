CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL,email TEXT NOT NULL UNIQUE,mobile TEXT NOT NULL UNIQUE,
 password TEXT NOT NULL, code TEXT NOT NULL UNIQUE,sponsor TEXT REFERENCES users(id),
 role TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('member','owner','finance','support','manager')),
 status TEXT NOT NULL DEFAULT 'active',version INTEGER NOT NULL DEFAULT 0,
 address TEXT DEFAULT '',avatar TEXT DEFAULT '',notify INTEGER DEFAULT 1, created TEXT NOT NULL, consent TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sandbox_authenticators (
 uid TEXT PRIMARY KEY REFERENCES users(id),secret TEXT NOT NULL,last_step BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY, email TEXT, purpose TEXT, digest TEXT, payload TEXT, expires BIGINT, attempts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS login_history(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),source TEXT, event TEXT,created TEXT);
CREATE INDEX IF NOT EXISTS login_rate ON login_history(source,created);
CREATE TABLE IF NOT EXISTS website_settings(name TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_categories(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY,name TEXT NOT NULL,category TEXT REFERENCES product_categories(name),description TEXT,spec TEXT,delivery TEXT,price BIGINT NOT NULL CHECK(price>0),mrp BIGINT NOT NULL CHECK(mrp>=price),stock INTEGER CHECK(stock>=0),rate INTEGER CHECK(rate BETWEEN 0 AND 10000),published INTEGER DEFAULT 0,created TEXT);
CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),private INTEGER,content TEXT);
CREATE TABLE IF NOT EXISTS product_images(id TEXT PRIMARY KEY,product TEXT REFERENCES products(id),url TEXT);
CREATE TABLE IF NOT EXISTS cart_items(uid TEXT REFERENCES users(id),product TEXT REFERENCES products(id),quantity INTEGER CHECK(quantity BETWEEN 1 AND 99),PRIMARY KEY(uid,product));
CREATE TABLE IF NOT EXISTS coupons(code TEXT PRIMARY KEY,discount INTEGER CHECK(discount BETWEEN 1 AND 90),expires TEXT);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),address TEXT,amount BIGINT CHECK(amount>0),delivery BIGINT,discount BIGINT,status TEXT,method TEXT,tracking TEXT DEFAULT '',created TEXT);
CREATE TABLE IF NOT EXISTS commission_rules(order_id TEXT PRIMARY KEY REFERENCES orders(id), seller TEXT REFERENCES users(id),cashback INTEGER NOT NULL,promotion INTEGER NOT NULL,bonus INTEGER NOT NULL,threshold BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(order_id TEXT REFERENCES orders(id),product TEXT REFERENCES products(id),name TEXT,quantity INTEGER,price BIGINT,rate INTEGER,PRIMARY KEY(order_id,product));
CREATE TABLE IF NOT EXISTS payment_transactions(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),order_id TEXT UNIQUE REFERENCES orders(id),gateway TEXT UNIQUE,payment TEXT UNIQUE,amount BIGINT CHECK(amount>0),status TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS payment_webhooks(id TEXT PRIMARY KEY, event TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS refunds(id TEXT PRIMARY KEY,tx TEXT UNIQUE REFERENCES payment_transactions(id),status TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS wallet_ledger(id TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users(id),amount BIGINT NOT NULL CHECK(amount<>0),kind TEXT,ref TEXT UNIQUE NOT NULL,created TEXT);
CREATE TABLE IF NOT EXISTS commissions(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),order_id TEXT REFERENCES orders(id),kind TEXT,amount BIGINT CHECK(amount>0),status TEXT,created TEXT, UNIQUE(uid,order_id,kind));
CREATE TABLE IF NOT EXISTS verification_requests(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),kind TEXT,payload TEXT,label TEXT,status TEXT,review TEXT DEFAULT '',created TEXT);
CREATE TABLE IF NOT EXISTS withdrawals(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),destination TEXT REFERENCES verification_requests(id),amount BIGINT CHECK(amount>0),fee BIGINT,status TEXT,reviewer TEXT REFERENCES users(id),reference TEXT UNIQUE,created TEXT);
CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),message TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS support_tickets(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),subject TEXT,status TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS support_messages(id TEXT PRIMARY KEY,ticket TEXT REFERENCES support_tickets(id),uid TEXT REFERENCES users(id),message TEXT,attachment TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS audit_logs(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),action TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS adjustments(id TEXT PRIMARY KEY,uid TEXT REFERENCES users(id),author TEXT REFERENCES users(id),reason TEXT,amount BIGINT,status TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS banners(id TEXT PRIMARY KEY,title TEXT,body TEXT,image TEXT,created TEXT);
CREATE INDEX IF NOT EXISTS ledger_owner ON wallet_ledger(uid,created);
CREATE INDEX IF NOT EXISTS user_orders ON orders(uid,created);
CREATE INDEX IF NOT EXISTS sponsor_id ON users(sponsor);
CREATE INDEX IF NOT EXISTS notices ON notifications(uid,created);
CREATE INDEX IF NOT EXISTS user_payments ON payment_transactions(uid,created);
CREATE INDEX IF NOT EXISTS user_commissions ON commissions(uid,created);
CREATE VIEW IF NOT EXISTS deposits AS SELECT * FROM payment_transactions WHERE order_id IS NULL;
CREATE VIEW IF NOT EXISTS wallets AS SELECT users.id,coalesce(sum(amount),0) AS balance FROM users LEFT JOIN wallet_ledger ON users.id=wallet_ledger.uid GROUP BY users.id;
CREATE VIEW IF NOT EXISTS referrals AS SELECT id,sponsor,created FROM users WHERE sponsor IS NOT NULL;
CREATE VIEW IF NOT EXISTS administrator_accounts AS SELECT id,role FROM users WHERE role<>'member';
CREATE VIEW IF NOT EXISTS bank_accounts AS SELECT id,uid,label,status FROM verification_requests WHERE kind<>'Identity';
