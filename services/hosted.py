"""Hosted PDF orders have no connection to wallet, referral or simulation balances."""
import hashlib,hmac,os,re,secrets
from flask import Blueprint,abort,current_app as app,redirect,request,render_template
from models import allowed,csrf,lock,notify,now,one,pg,require,run,uid,val
from services.guide import PRICE,guide_bytes

hosted=Blueprint('hosted',__name__)

def page():
    name=os.getenv('GUIDE_PAGE_ID','')
    if not re.fullmatch('pl_[a-zA-Z0-9]+',name):return ''
    if not (app.testing or (pg() and app.config['PRODUCTION'])):return ''
    if os.getenv('GUIDE_SALES')!='enabled' or len(os.getenv('GUIDE_WEBHOOK_SECRET',''))<32:return ''
    if not os.getenv('GUIDE_MERCHANT_ID') or not guide_bytes():return ''
    return 'https://pages.razorpay.com/'+name+'/view'

def owned(user):
    return bool(val("SELECT count(*) FROM guide_orders WHERE uid=? AND state='paid'",user))

@hosted.post('/guide/order')
@allowed()
def order():
    url=page()
    require(url,'Guide checkout is closed.')
    who=uid()
    one('SELECT id FROM users WHERE id=?'+lock(),who)
    if owned(who):return redirect('/dashboard')
    ref=val("SELECT ref FROM guide_orders WHERE uid=? AND state='pending'",who)
    if not ref:
        ref='G'+secrets.token_hex(12).upper()
        run("INSERT INTO guide_orders VALUES(?,?,?,'pending',NULL,?,?)",ref,who,now(),PRICE,now())
    return render_template('guide_order.html',reference=ref,url=url+'?growth_order_reference='+ref)

@hosted.post('/webhook/guide')
@csrf.exempt
def receive():
    key=os.getenv('GUIDE_WEBHOOK_SECRET','')
    merchant=os.getenv('GUIDE_MERCHANT_ID','')
    signature=request.headers.get('X-Razorpay-Signature','')
    if len(key)<32 or not merchant or not re.fullmatch('[0-9a-f]{64}',signature):abort(403)
    if request.content_length is None or request.content_length>262144:abort(413)
    body=request.get_data()
    if not hmac.compare_digest(hmac.digest(key.encode(),body,'sha256').hex(),signature):abort(403)
    event=request.get_json(silent=True)
    if not isinstance(event,dict) or event.get('account_id')!=merchant:abort(403)
    kind=event.get('event')
    if kind not in ('payment.captured','refund.processed'):return '',204
    refund=kind=='refund.processed'
    try:
        obj=event['payload']['refund' if refund else 'payment']['entity']
        payment=obj['payment_id' if refund else 'id']
        amount=obj['amount']
        if type(amount)!=int or amount<=0 or obj['currency']!='INR':abort(400)
        if not isinstance(payment,str) or not re.fullmatch('pay_[a-zA-Z0-9]+',payment):abort(400)
        if refund and obj['status']!='processed':abort(400)
        if not refund and (obj['status']!='captured' or obj['captured'] is not True):abort(400)
        ident=obj['id']
        if refund and (not isinstance(ident,str) or not re.fullmatch('rfnd_[a-zA-Z0-9]+',ident)):abort(400)
    except (KeyError,TypeError):abort(400)
    if pg():run('SELECT pg_advisory_xact_lock(?)',int(hashlib.sha256(payment.encode()).hexdigest()[:15],16))
    if not run("INSERT INTO guide_events VALUES(?,?,?,?,'review',?) ON CONFLICT DO NOTHING",ident,payment,kind,amount,now()).rowcount:return '',204
    refunded=val("SELECT sum(amount) FROM guide_events WHERE payment=? AND kind='refund.processed'",payment)
    if refund:
        row=one('SELECT * FROM guide_orders WHERE payment=?'+lock(),payment)
        if not row or refunded<PRICE:return '',204
        run("UPDATE guide_orders SET state='refunded',updated=? WHERE payment=?",now(),payment)
        notify(row['uid'],'Guide payment refunded. Reference '+row['ref'])
    else:
        notes=obj.get('notes')
        if not isinstance(notes,dict) or amount!=PRICE or obj.get('amount_refunded',0):return '',204
        ref=notes.get('growth_order_reference') or notes.get('Growth Order Reference')
        if not isinstance(ref,str) or not re.fullmatch('G[A-F0-9]{24}',ref):return '',204
        row=one("SELECT * FROM guide_orders WHERE ref=? AND state='pending'"+lock(),ref)
        if not row or refunded:return '',204
        run("UPDATE guide_orders SET state='paid',payment=?,updated=? WHERE ref=?",payment,now(),ref)
        notify(row['uid'],'Payment verified. Download your gardening guide on your dashboard.')
    run("UPDATE guide_events SET outcome='matched' WHERE event_id=?",ident)
    return '',204
