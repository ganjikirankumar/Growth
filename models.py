import sqlite3, secrets, base64, hashlib, json, re, os, io
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from flask import current_app as app,g,session,redirect,abort,flash,request,render_template
from flask_wtf.csrf import CSRFProtect
from cryptography.fernet import Fernet
from config import ROOT

csrf=CSRFProtect()
IST=timezone(timedelta(hours=5,minutes=30))
def now(delta=0):
    return (datetime.now(IST)-timedelta(seconds=delta)).isoformat(timespec='microseconds')
def new(prefix=''):
    return prefix+secrets.token_hex(8).upper()
def pg():
    return app.config['DATABASE'].startswith(('postgres://','postgresql://'))
def db():
    if 'db' not in g:
        if pg():
            import psycopg
            from psycopg.rows import dict_row
            g.db=psycopg.connect(app.config['DATABASE'],row_factory=dict_row,connect_timeout=10)
        else:
            (ROOT/'instance').mkdir(exist_ok=True)
            g.db=sqlite3.connect(app.config['DATABASE'],timeout=15)
            g.db.row_factory=sqlite3.Row
            g.db.execute('pragma foreign_keys=on')
            if request and request.method=='POST':g.db.execute('BEGIN IMMEDIATE')
    return g.db
def run(sql,*args):
    return db().execute(sql.replace('?','%s') if pg() else sql,args)
def rows(sql,*args):
    return [dict(r) for r in run(sql,*args).fetchall()]
def one(sql,*args):
    r=run(sql,*args).fetchone()
    return dict(r) if r else {}
def val(sql,*args):
    return next(iter(one(sql,*args).values()),None) or 0
def lock():
    return ' FOR UPDATE' if pg() else ''
def insert(table,**fields):
    run("INSERT INTO "+table+" ("+",".join(fields)+") VALUES ("+",".join('?' for _ in fields)+")",*fields.values())
def init_schema():
    sql=(ROOT/'migrations/schema.sql').read_text()+'\n'+(ROOT/'migrations/upgrade.sql').read_text()+'\n'+(ROOT/'migrations/mobile.sql').read_text()+'\n'+(ROOT/'migrations/guide.sql').read_text()+'\n'+(ROOT/'migrations/manual.sql').read_text()+'\n'+(ROOT/'migrations/sales.sql').read_text(encoding='utf-8-sig')+'\n'+(ROOT/'migrations/fulfilment.sql').read_text(encoding='utf-8-sig')+'\n'+(ROOT/'migrations/recharge.sql').read_text()+'\n'+(ROOT/'migrations/earnings.sql').read_text()+'\n'+(ROOT/'migrations/wallet.sql').read_text()
    if pg():
        db().execute(sql.replace('VIEW IF NOT EXISTS','OR REPLACE VIEW'))
        db().execute((ROOT/'migrations/postgres.sql').read_text())
    else:
        db().executescript(sql)
        for table in ('wallet_ledger','audit_logs'):
            for event in ('UPDATE','DELETE'):
                run(f"CREATE TRIGGER IF NOT EXISTS {table}_{event} BEFORE {event} ON {table} BEGIN SELECT RAISE(ABORT,'Append only'); END")
    db().commit()
def seed():
    require(not app.config['LIVE'] and settings().get('environment')!='live','Samples are disabled on a live database.')
    for i,(name,cat,spec,price,mrp,description) in enumerate([
        ('Desi Tomato Seeds','Seeds','50 seeds',89,119,'Start in moist soil and transplant to a sunny spot once the first true leaves appear.'),
        ('Rama Tulsi Plant','Plants','12 cm clay pot',199,249,'A fragrant holy basil plant for sunny balconies. Water when the topsoil feels dry.'),
        ('Garden Hand Tool Set','Tools','Trowel and cultivator',549,699,'Wooden handles and steel heads for loosening soil and transplanting seedlings.'),
        ('Organic Vermicompost','Soil care','2 kg bag',249,299,'Mix a small handful into your potting soil before planting or use as a top dressing.')]):
        pid='GR00'+str(i+1)
        if one('SELECT id FROM products WHERE id=?',pid):continue
        run('INSERT INTO product_categories(name) VALUES (?) ON CONFLICT DO NOTHING',cat)
        insert('products',id=pid,name=name,category=cat,spec=spec,price=price*100,mrp=mrp*100,stock=25,description=description,delivery='Dispatch in 2–4 business days',published=1,rate=500,created=now())
        insert('product_images',id=new(),product=pid,url=f'/static/images/{i}.webp')
    db().commit()
class Problem(Exception):pass
def require(cond,message):
    if not cond:raise Problem(message)
def field(name,limit=160,optional=False):
    value=request.form.get(name,'').strip()
    require((optional or value) and len(value)<=limit,'Check '+name.replace('_',' ')+'.')
    return value
def number(name,minimum=0,maximum=100000,scale=1):
    try:
        n=Decimal(field(name,16))*scale
        require(n.is_finite() and minimum<=n<=maximum and int(n)==n,'Check amount or quantity for '+name)
        return int(n)
    except (InvalidOperation,ValueError,OverflowError):raise Problem('Invalid '+name)
def money(n):
    return '₹'+format(Decimal(n or 0)/100,',.2f').removesuffix('.00')
def cipher():
    return Fernet(app.config['DATA_KEY'] or base64.urlsafe_b64encode(hashlib.sha256(('local-data:'+app.secret_key).encode()).digest()))
def seal(data):
    return cipher().encrypt(json.dumps(data).encode()).decode()
def unseal(data):
    return json.loads(cipher().decrypt(data.encode()))
def admin_identity(user):
    restriction=g.cfg.get('admin_email_sha256')
    return not restriction or (user['role']=='owner' and hashlib.sha256(user['email'].lower().encode()).hexdigest()==restriction)

def allowed(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args,**kw):
            if not g.user:return redirect('/login')
            if roles and g.user['role'] not in roles:abort(403)
            return fn(*args,**kw)
        return wrapper
    return decorator
def audit(action):
    insert('audit_logs',id=new(),uid=g.user['id'] if g.get('user') else None,action=action,created=now())
def notify(uid,msg):
    if uid and os.getenv("RESEND_API_KEY") and not app.testing and not g.get('outbox'):
        address=val('SELECT email FROM users WHERE id=? AND notify=1',uid)
        if address and not address.endswith('.invalid'):g.outbox=[(address,'You have a new account update. Sign in to Growth to read your notifications.')]
    insert('notifications',id=new(),uid=uid,message=msg,created=now())
def upload(f,private=False):
    from PIL import Image, ImageOps
    try:
        im=Image.open(f.stream,formats=('PNG','JPEG','WEBP'))
        require(im.width*im.height<=12000000,'Image too large.')
        im=ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((1400,1400))
        buf=io.BytesIO()
        im.save(buf,'WEBP',quality=87)
    except Exception:raise Problem('Choose a JPEG, PNG or WebP image under 12 megapixels.')
    mid=new()
    insert('media',id=mid,uid=g.user['id'],private=int(private),content=seal(base64.b64encode(buf.getvalue()).decode()))
    return '/media/'+mid
def settings():
    return {r['name']:r['value'] for r in rows('SELECT * FROM website_settings')}
def save_setting(name,value):
    run('INSERT INTO website_settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',name,value)
def wallet_enabled():
    if app.config['PRODUCTION'] and not app.config['LIVE']:return False
    return not app.config['LIVE'] or os.getenv('GROWTH_PURCHASE_WALLET_APPROVED')=='yes'
def gateway():
    if app.config['PRODUCTION'] and not app.config['LIVE']:return False
    prefix='rzp_live_' if app.config['LIVE'] else 'rzp_test_'
    return bool(app.config['RZ_ID'].startswith(prefix) and app.config['RZ_SECRET'] and (not app.config['LIVE'] or app.config['RZ_HOOK']) and g.cfg.get('gateway','on')=='on')
def go(path,msg):
    flash(msg)
    return redirect(path)
def uid():
    return g.user['id']
def summary(user):
    x=one("""SELECT coalesce(sum(amount),0) balance,
    coalesce(sum(CASE WHEN kind IN ('Reward','Reversal','Hold','Release') THEN amount ELSE 0 END),0) earned,
    coalesce(sum(CASE WHEN amount>0 THEN amount ELSE 0 END),0) credits,
    coalesce(sum(CASE WHEN amount<0 THEN -amount ELSE 0 END),0) debits
    FROM wallet_ledger WHERE uid=?""",user)
    x['eligible']=max(0,min(x['balance'],x['earned']))
    x['purchase']=max(0,x['balance']-max(0,x['earned']))
    return x
def post(user,n,kind,ref):
    one('SELECT id FROM users WHERE id=?'+lock(),user)
    if kind=='Purchase':require(n<0 and summary(user)['purchase']>=-n,'Insufficient purchase balance.')
    if kind=='Hold':require(n<0 and summary(user)['eligible']>=-n,'Insufficient eligible earnings.')
    if n<0 and kind not in ('Reversal','Deposit refund'):require(summary(user)['balance']>=-n,'Insufficient available balance.')
    insert('wallet_ledger',id=new('L'),uid=user,amount=n,kind=kind,ref=ref,created=now())
    notify(user,kind+' · '+money(n)+' · '+ref)
def products():
    return rows("""SELECT p.*,(SELECT url FROM product_images WHERE product=p.id ORDER BY id LIMIT 1) image FROM products p WHERE published=1 ORDER BY created,id""")
