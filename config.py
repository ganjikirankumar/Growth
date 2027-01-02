import os, secrets
from pathlib import Path
from datetime import timedelta
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

ROOT=Path(__file__).resolve().parent
ORIGIN=(os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL","")).rstrip("/")
PROD=os.getenv("GROWTH_ENV")=="production"
URL=os.getenv("DATABASE_URL","")
SECRET=os.getenv("SECRET_KEY","")
KEY=os.getenv("DATA_KEY","")
if PROD and (not URL.startswith(("postgresql://","postgres://")) or len(SECRET)<40 or not KEY or not ORIGIN.startswith('https://')):
    raise RuntimeError("Configure PostgreSQL, SECRET_KEY, DATA_KEY and PUBLIC_URL")
if not SECRET:
    folder=ROOT/"instance"
    folder.mkdir(exist_ok=True)
    file=folder/"local.key"
    if not file.exists(): file.write_text(secrets.token_hex(40))
    SECRET=file.read_text().strip()

class Config:
    SECRET_KEY=SECRET
    DATABASE=URL or str(ROOT/"instance"/"growth.db")
    DATA_KEY=KEY
    PRODUCTION=PROD
    SESSION_COOKIE_HTTPONLY=True
    SESSION_COOKIE_SAMESITE='Lax'
    SESSION_COOKIE_SECURE=PROD
    PERMANENT_SESSION_LIFETIME=timedelta(days=14)
    SESSION_REFRESH_EACH_REQUEST=False
    MAX_CONTENT_LENGTH=5*1024*1024
    WTF_CSRF_TIME_LIMIT=7200
    RZ_ID=os.getenv('RAZORPAY_LIVE_KEY_ID') or os.getenv('RAZORPAY_KEY_ID','')
    RZ_SECRET=os.getenv('RAZORPAY_LIVE_KEY_SECRET') if os.getenv('RAZORPAY_LIVE_KEY_ID') else os.getenv('RAZORPAY_KEY_SECRET','')
    RZ_HOOK=os.getenv('RAZORPAY_WEBHOOK_SECRET','')
    LIVE=os.getenv('GROWTH_PAYMENTS')=='live'
    MANUAL_EARNINGS_APPROVED=os.getenv('GROWTH_MANUAL_EARNINGS_APPROVED')=='yes'
    AUTO_PAYOUT=os.getenv('GROWTH_AUTO_PAYOUT')=='yes'
    X_ACCOUNT=os.getenv('RAZORPAYX_ACCOUNT_NUMBER','')
    X_ID=os.getenv('RAZORPAYX_KEY_ID','')
    X_SECRET=os.getenv('RAZORPAYX_KEY_SECRET','')
    X_HOOK=os.getenv('RAZORPAYX_WEBHOOK_SECRET','')
    PUBLIC_URL=ORIGIN
    PORT=int(os.getenv('PORT','4880'))
