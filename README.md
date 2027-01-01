# Growth

Grow Together, Earn Together

This is a sandbox storefront and member portal built with Flask and Jinja. Local testing uses SQLite. The cloud configuration uses PostgreSQL, Alembic and Gunicorn. All times use IST. Money is stored as whole paise and rates as basis points. Amounts displayed in the app are INR.

## Windows quick start

1. Extract the entire ZIP to a writable folder. Install 64-bit Python 3.12 or later with the Python launcher and pip if needed. The first launch requires internet access for packages.
2. Double-click **CreateOwner.cmd** once. Type an owner email address, a ten-digit Indian mobile number and a unique password of at least 14 characters. The password stays hidden. Use test details locally. No default owner or password is included.
3. Double-click **Start.cmd**. Leave that console open. Open [Growth](http://127.0.0.1:4880/) if your browser does not launch.
4. Sign in with your owner email. With no email settings, the local console shows a six-digit code. This is only for use on your own machine. Visit [Administration](http://127.0.0.1:4880/admin). To create a normal account, log out and choose Join Growth. Choose a unique username and a 10-digit Indian mobile number. Save the private recovery key shown once on the dashboard.
5. To stop the server press Ctrl+C. Start.cmd reopens the same database. Keep the instance directory and its local.key together and private. The local development server binds to loopback only.

The local catalogue starts with four illustrative products, generated product images, prices, stock counts and sample commission rates. Replace them with your own approved listings before publication. Cloud setup starts empty unless the sandbox catalogue is explicitly enabled. Add a category, then a product with one or more photos and tick Publish. Unpublish retains order history.

## Try the workflows

- A customer can reserve products without a payment account, inspect the pending invoice, and cancel under My orders. The stock returns once. Unpaid reservations require manual release. A reservation is not a payment.
- An owner can assign an existing registered account to Finance, Manager (users and verification) or Support. Assign Member to remove staff access. Changes invalidate existing sessions. Staff sign-in requires a code. Finance can propose a test adjustment with a reason. A different authorized reviewer must approve it. Such credits are not eligible earnings.
- To exercise provider checkout, configure the test credentials below. A verified captured payment creates eligible pending rewards. The owner moves the order through processing, shipping and delivery. Finance or the owner can then approve rewards. Refunds reverse issued rewards. Review any negative wallet before taking further action.
- A direct seller code takes precedence over the sponsor on a purchase. A single product commission is calculated on discounted merchandise only. Optional promotion and cashback go to the buyer. A sales bonus applies only to eligible merchandise sales meeting the configured threshold. Rates are frozen at checkout. Purchase-wallet orders can earn reviewed sale rewards. Commission funds cannot be recycled into purchases. No payout is created by a signup or deposit.
- Test identity and destination submissions use encrypted storage, additional verification and manual review. Use fictional details only. Never upload government IDs. Approved earnings can be held for a withdrawal. Cancellation or rejection releases the hold. A second staff member must approve a reviewed request. No action sends money or marks an unverified payout completed.
- Reports include search, dates, CSV and PDF. CSV amounts and administrative PDF amounts are in paise and rates in basis points. Sales measure confirmed order totals, including delivery. They do not measure company profit. The daily charts require access to the Chart.js CDN. The underlying figures are available without it.

## Configuration

Copy .env.example to .env for local overrides. Never commit the .env file. The Windows launcher works without this file.

For email, set RESEND_API_KEY and SMTP_FROM to use an approved Resend sender over HTTPS. SMTP is an alternative for OTP on a host that permits it. Configure SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and SMTP_FROM for STARTTLS. Production never prints verification codes. Public registration uses a username and password without an external verification service. Legacy recovery and administrative MFA remain separate. Member in-app notifications remain in the database. Optional account email alerts use Resend.

The default sandbox accepts only Razorpay **test** keys. Set RAZORPAY_KEY_ID beginning with rzp_test_, RAZORPAY_KEY_SECRET, and an independent RAZORPAY_WEBHOOK_SECRET on the server. Subscribe the test endpoint at /webhook/razorpay on the HTTPS site to payment.captured, payment.failed and refund.processed. Configure automatic capture. Payment methods are supplied by the provider. Check the account's available methods in test checkout. Reconcile from Administration → Payments. Verify test capture, repeated delivery, full refund and failed payments with the merchant account before relying on the integration. Test deposits are limited to ₹100–₹50,000. An owner can request a full order refund below ₹10,000. Larger cases require external review and reconciliation. Partial refunds are not automated. No live key is supplied. The optional RazorpayX adapter verifies externally authorized payouts.

## Standard Checkout

In test mode set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in the ignored .env file or your host's environment settings. Signed webhooks require a separate RAZORPAY_WEBHOOK_SECRET. If absent, callbacks and manual status checks still work in test mode. Live mode always requires the webhook secret.

Start the server, register or sign in and add a product, enter a delivery address and choose Razorpay test checkout. Select Continue, then Open test checkout. Choose a test payment method in the provider's modal. Check My orders after a successful capture. Close the modal and reopen it to test retry handling. If the connection drops, use Check payment status before retrying.

POST /api/create-order takes JSON with transaction_id from the signed-in member's pending payment. Optional amount in paise and currency must match the stored amount and INR. It returns order_id, amount and currency. POST /api/verify-payment takes razorpay_order_id, razorpay_payment_id and razorpay_signature. Both routes require a session and X-CSRFToken. The backend verifies the signature against the stored provider order and checks captured payment and paid order status before fulfillment. Never put the secret in a template, browser script or Git.

## Cloud setup

1. Use a new private GitHub repository named Growth. If it does not exist, **Publish.cmd** creates it with Git for Windows and the GitHub CLI. Check the CLI account before running. If it already exists, use the normal Git add, commit and push workflow on its default branch. Do not put any credentials, customer uploads, databases or backups into Git.
2. Use the Growth database in Neon. Copy the TLS PostgreSQL connection string for the growth database into the hosting secret DATABASE_URL. Use a direct connection for migrations and backups. Check the hosting region and data-handling obligations before storing customer information.
3. Use Render → New → Blueprint and select the repository. The included render.yaml requests a free Singapore Python service. Set PUBLIC_URL to the actual HTTPS origin. Configure the email values above. Render generates SECRET_KEY. Generate a separate persistent DATA_KEY with the command below after installing the requirements. Keep a protected copy outside Git. Replacing this key without migration would make existing encrypted data unreadable.
4. Startup runs alembic upgrade head before Gunicorn. The baseline migration is designed to apply to the prepared Growth schema or a fresh database. Confirm /health responds. Point a custom domain to the service via Render and update PUBLIC_URL and webhooks to match the verified HTTPS origin.
5. Bootstrap the production owner once from a trusted terminal with the production DATABASE_URL, GROWTH_ENV, PUBLIC_URL, SECRET_KEY and DATA_KEY set securely. Run python -m flask --app app owner after migrations. Do not use a test owner. Sign in and configure the policies, business information, support contacts, actual stock and delivery details. The optional flask sandbox-catalogue command loads the four samples into an empty test catalogue only. Use /health/db to check database connectivity.

Generate an encryption key in PowerShell

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## Tests and maintenance

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe backup.py
```

The same tests run via python -m unittest discover -s tests -v. Each test uses a temporary SQLite database and the gateway fixture is isolated from the application. Run the backup command with the correct environment. PostgreSQL needs pg_dump on PATH. Encrypt and move backups to protected storage, set a retention schedule and verify restores on a separate database. The package does not schedule a backup or rotate secrets for you.

## Separate live environment after approval

Keep the deployed sandbox database in test mode permanently. Do not copy sample data, test balances or verification records into production. Complete the merchant's business and website reviews, KYC and payout activation with the provider. Obtain independent legal and technical review before handling customer funds.

1. Use a new empty PostgreSQL database, separate encryption and session secrets, verified email sender and HTTPS origin. Supply keys through the hosting environment only. The production administrator must set GROWTH_PAYMENTS=live and GROWTH_MERCHANT_APPROVED=yes only after the provider has approved the business. Supply the live Razorpay checkout key pair and independent webhook secret. Never mix test and live accounts.
2. Run alembic upgrade head, then python -m flask --app app prepare-live once on the empty database. Run python -m flask --app app owner to create the owner. Use the Gunicorn command in render.yaml without sample seeding. The live database marker is checked on requests. Live mode disables simulations, sample listings, adjustments and reservations. Purchase-wallet use requires a separate approval flag. Registration and checkout start closed. In Administration, replace every draft policy, add support contacts, publish only genuine stock, and validate launch readiness before opening the store.
3. For provider-side transfers use an activated RazorpayX account and approved server IPs. Supply RAZORPAYX_KEY_ID, RAZORPAYX_KEY_SECRET and RAZORPAYX_WEBHOOK_SECRET. Subscribe /webhook/razorpayx to payout lifecycle events. Keep this signing secret separate from the payments webhook. Finance must verify identity and the destination through authorized services and complete two-person withdrawal review. Never pay based solely on member-submitted details.
4. Authorize transfers in the provider dashboard. Use the exact approved withdrawal ID as the reference, the verified destination and the requested amount less the fee. Check existing transfers first. With automatic dispatch disabled, Growth does not initiate a transfer. It reconciles the provider payout ID, reference, currency, net amount and destination against the withdrawal. Only processed transfers count as complete. Signed webhooks or the Verify payout control recheck the provider and release a failed or reversed hold once. Test full reconciliation in the provider sandbox before any live use.

## Release boundaries

This build is for evaluation. The policy copy is editable draft text. It has no legal signoff. It has no PayLUM integration, automated PAN, KYC or bank checks, enabled automatic transfers or live wallet deposits, investment products, SMS or browser push delivery. Mobile support is via the installable web app and a session-protected /api/v1/me endpoint. There is no native mobile client. Only public static assets are cached. Production work still includes independent security and compliance review, approved payment, wallet and payout services, fraud monitoring, settlement and accounting controls, identity provider integration, tax invoices, delivery operations, backup scheduling, abuse and load testing, provider tests and deployment validation. Keep sandbox and real customer records separate.

## Sandbox plans and administration

Run Alembic through revision 004 before starting the service. Public signup at /register grants member access only. Phone numbers are unique and unverified. No SMS or email account is needed. New members should store their recovery key offline. Sensitive financial requests require a password and this separate key. The wallet view initializes the balance at zero without a fabricated ledger entry.

Use /forgot/key for self-service recovery or /forgot to request owner review. The requester must keep the same browser session. The owner can approve at /admin/recovery only after matching the specific request ID and independently verifying identity against pre-existing evidence. Reject if uncertain. Never ask for a password or recovery key. Approval lasts at most 15 minutes. Reset revokes old sessions and replaces the key. Existing members can use /forgot/legacy. The restricted owner's /owner-setup invitation and authenticator are unchanged.

Use /admin/plans to create, preview and publish. Daily amounts are in INR with paise precision. Clear the optional daily field to recalculate after editing. Approval starts the clock. /admin/activations shows pending and active requests, with separate credit records. The service checks every five minutes while awake and catches up on reads. For independent scheduling on an always-on host run `python -m flask --app app credit-plans` every five minutes. Run against the sandbox only. Render free services may sleep.

## Reconciliation and controlled features

Import an IST day at /admin/settlements. Continue pages until fewer than 100 rows return. Reimport pending dates after processing. Reconcile unmatched entries and bank credits against the provider statement. Totals cover matched Growth payment and refund entries only. CSV values use paise. Use /admin/referral_flags to investigate common networks or reciprocal links.

Keep GROWTH_PURCHASE_WALLET_APPROVED unset until separate wallet authorization and operational controls are confirmed. Only then set it to yes on an approved live store. Independent approval and identity checks remain required for withdrawals.

Automatic provider dispatch defaults off. To test separately use approved RazorpayX test credentials, webhook, authorized source IP, RAZORPAYX_ACCOUNT_NUMBER and GROWTH_AUTO_PAYOUT=yes. Supply the matching RazorpayX fund account ID when approving. Never initiate a second manual transfer for a queued request. The worker persists the attempt before dispatch, uses the withdrawal ID for idempotency and leaves uncertain results in Processing for reconciliation. Verify provider records before resolving a timeout. The optional command `python -m flask --app app process-payouts` also processes approved queued requests.

Before each release create a protected database backup or Neon restore point. Restore to a separate database, use the matching encryption key, run migrations and verify totals and role access before switching traffic. Keep automatic payouts disabled on restore and reconcile provider records before re-enabling.

The Lucide icon subset is covered by static/lucide-license.txt. The imagery is illustrative and does not represent a verified vendor or inventory.
