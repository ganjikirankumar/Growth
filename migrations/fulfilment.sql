CREATE TABLE IF NOT EXISTS checkout_bindings(
 ref TEXT PRIMARY KEY REFERENCES hosted_sales(ref), provider_order TEXT UNIQUE NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shipments(
 ref TEXT PRIMARY KEY REFERENCES hosted_sales(ref), stage TEXT NOT NULL CHECK(stage IN ('Packing','Shipped','Out for delivery','Delivered','Returned')),
 courier TEXT, tracking TEXT, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shipping_history(
 id TEXT PRIMARY KEY, ref TEXT NOT NULL REFERENCES hosted_sales(ref), stage TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refund_requests(
 ref TEXT PRIMARY KEY REFERENCES hosted_sales(ref), actor TEXT NOT NULL REFERENCES users(id), amount BIGINT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL
);
