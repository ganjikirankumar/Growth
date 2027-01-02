CREATE TABLE IF NOT EXISTS digital_assets(
 id TEXT PRIMARY KEY, body TEXT NOT NULL, digest TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hosted_catalog(
 product TEXT PRIMARY KEY, page TEXT UNIQUE, price BIGINT NOT NULL CHECK(price>=100),
 asset TEXT, active INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL
);
INSERT INTO hosted_catalog(product,price,asset,active,updated) VALUES('GDG01',19900,'guide',1,'2027-01-01') ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS hosted_sales(
 ref TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id), product TEXT NOT NULL,
 title TEXT NOT NULL,image TEXT,page TEXT NOT NULL,amount BIGINT NOT NULL CHECK(amount>=100),
 asset TEXT,address TEXT,state TEXT NOT NULL CHECK(state IN ('pending','paid','failed','expired','cancelled','refunded')),
 payment TEXT UNIQUE,method TEXT,created TEXT NOT NULL,updated TEXT NOT NULL,paid_at TEXT,
 refunded BIGINT NOT NULL DEFAULT 0,fee BIGINT,tax BIGINT
);
CREATE UNIQUE INDEX IF NOT EXISTS hosted_one_open ON hosted_sales(uid,product) WHERE state='pending';
CREATE UNIQUE INDEX IF NOT EXISTS hosted_one_download ON hosted_sales(uid,product) WHERE state='paid' AND asset IS NOT NULL;
INSERT INTO hosted_sales(ref,uid,product,title,image,page,amount,asset,state,payment,created,updated,paid_at,refunded)
 SELECT ref,uid,'GDG01','Growth Digital Gardening Guide','/static/images/guide-cover.webp','pl_UJ7ahNatCm76i4',amount,'guide',state,payment,created,updated,CASE WHEN state='paid' THEN updated END,CASE WHEN state='refunded' THEN amount ELSE 0 END FROM guide_orders WHERE 1=1 ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS merchant_batches(
 id TEXT PRIMARY KEY,amount BIGINT NOT NULL,fees BIGINT,tax BIGINT,utr TEXT,processed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hosted_attempts(
 id TEXT PRIMARY KEY,ref TEXT NOT NULL REFERENCES hosted_sales(ref),method TEXT,created TEXT NOT NULL
);
