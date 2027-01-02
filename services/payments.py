from flask import Blueprint
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import hmac
from models import *

payments=Blueprint('payments',__name__)
class GatewayError(Problem):
    def __init__(self,status=500):
        self.status=status
        super().__init__('Gateway authentication failed.' if status==401 else 'Gateway unavailable. Check payment status before retrying.')

def api(path,data=None,store=False):
    if store:
        from services.commerce import credentials
        require(credentials() and (path=='orders' or data is None),'Live product API unavailable.')
    else:require(gateway(),'Payment gateway is not configured.')
    if path=='orders':
        try:
            import razorpay
            client=razorpay.Client(auth=(app.config['RZ_ID'],app.config['RZ_SECRET']))
            def check_auth(response,*args,**kwargs):
                if response.status_code==401:response.raise_for_status()
            client.session.hooks['response'].append(check_auth)
            return client.order.create(data=data,timeout=12)
        except Exception as exc:
            code=getattr(getattr(exc,'response',None),'status_code',None)
            denied=code==401 or 'authentication' in str(exc).lower() or 'invalid api key' in str(exc).lower()
            raise GatewayError(401 if denied else 500) from None
    auth=base64.b64encode((app.config['RZ_ID']+':'+app.config['RZ_SECRET']).encode()).decode()
    req=Request('https://api.razorpay.com/v1/'+path,data=json.dumps(data).encode() if data else None,headers={'Authorization':'Basic '+auth,'Content-Type':'application/json'})
    if path.endswith('/refund') and data:
        req.add_header('X-Refund-Idempotency',data['receipt'])
    try:
        with urlopen(req,timeout=10) as r:return json.load(r)
    except HTTPError as exc:raise GatewayError(401 if exc.code==401 else 500) from None
    except Exception:raise GatewayError() from None
def start(amount,order=None):
    require(order or wallet_enabled(),'Wallet deposits are disabled in live mode.')
    tid=new('T')
    require(gateway() and amount>=100,'Checkout is unavailable or below ₹1.')
    insert('payment_transactions',id=tid,uid=uid(),order_id=order,gateway=None,amount=amount,status='Pending',created=now())
    return redirect('/pay/'+tid)
def json_fields(*names):
    data=request.get_json(silent=True)
    require(isinstance(data,dict) and all(isinstance(data.get(k),str) and 0<len(data[k])<=100 for k in names),'Missing or invalid checkout fields.')
    return data

@payments.errorhandler(Problem)
def checkout_error(exc):
    if request.path.startswith('/api/'):
        return {'error':str(exc)},getattr(exc,'status',400)
    if request.endpoint in ('payments.hook','payments.payout_hook'):return 'Rejected',400
    return render_template('message.html',title='Payment unavailable',message=str(exc)),400

@payments.post('/api/create-order')
@allowed()
def create_order():
    data=json_fields('transaction_id')
    t=one('SELECT * FROM payment_transactions WHERE id=? AND uid=?'+lock(),data['transaction_id'],uid())
    require(t and t['status'] in ('Pending','Failed'),'Payment is not pending.')
    require(t['order_id'] or wallet_enabled(),'Recharge unavailable.')
    amount=t['amount']
    supplied=data.get('amount',amount)
    require(type(supplied) is int and amount>=100 and supplied==amount and data.get('currency','INR')=='INR','Amount must match the INR checkout and be at least 100 paise.')
    if not gateway():raise GatewayError()
    if not t['gateway']:
        remote=api('orders',dict(amount=amount,currency='INR',receipt=t['id']))
        if not (isinstance(remote,dict) and remote.get('amount')==amount and remote.get('currency')=='INR'
                and remote.get('receipt')==t['id'] and re.fullmatch(r'order_[A-Za-z0-9]+',str(remote.get('id','')))):
            raise GatewayError()
        t['gateway']=remote['id']
        run('UPDATE payment_transactions SET gateway=? WHERE id=?',t['gateway'],t['id'])
    return {'order_id':t['gateway'],'amount':amount,'currency':'INR'}

@payments.post('/api/verify-payment')
@allowed()
def verify_payment():
    data=json_fields('razorpay_order_id','razorpay_payment_id','razorpay_signature')
    t=one('SELECT * FROM payment_transactions WHERE gateway=? AND uid=?'+lock(),data['razorpay_order_id'],uid())
    require(t and data.get('transaction_id',t['id'])==t['id'],'Unknown payment order.')
    pid=data['razorpay_payment_id']
    signature=data['razorpay_signature']
    require(re.fullmatch(r'pay_[a-zA-Z0-9]+',pid) and re.fullmatch('[0-9a-f]{64}',signature)
            and valid(app.config['RZ_SECRET'],(t['gateway']+'|'+pid).encode(),signature),'Invalid payment signature.')
    sync(t['id'],pid)
    status=val('SELECT status FROM payment_transactions WHERE id=?',t['id'])
    if status!='Successful':return {'error':'Payment was not captured.'},400
    return {'success':True,'status':status}

def reward(oid):
    order=one('SELECT * FROM orders WHERE id=?'+lock(),oid)
    sponsor=val('SELECT sponsor FROM users WHERE id=?',order['uid'])
    rule=one('SELECT * FROM commission_rules WHERE order_id=?',oid)
    seller=rule.get('seller') or sponsor
    if g.cfg.get('referrals')=='off':seller=None
    if seller and (seller==order['uid'] or val("SELECT sponsor FROM users WHERE id=?",seller)==order['uid']):
        insert('referral_reviews',order_id=oid,reason='Self or reciprocal seller link blocked',created=now())
        seller=None
    if seller and val("""SELECT count(*) FROM login_history a JOIN login_history b ON a.source=b.source
            WHERE a.uid=? AND b.uid=? AND a.event='Signed in' AND b.event='Signed in' AND a.created>? AND b.created>?""",seller,order['uid'],now(86400),now(86400)):
        insert('referral_reviews',order_id=oid,reason='Buyer and referrer shared a recent network. Review before approval.',created=now())
    items=rows('SELECT * FROM order_items WHERE order_id=?',oid)
    subtotal=sum(i['price']*i['quantity'] for i in items)
    total=sum(i['price']*i['quantity']*i['rate'] for i in items)*(subtotal-order['discount'])//(10000*subtotal)
    net=subtotal-order['discount']
    recipients=[(seller,'Direct sale' if rule.get('seller') else 'Referral sale',total)]
    if rule:
        recipients.extend([(order['uid'],'Cashback',net*rule['cashback']//10000),
                           (order['uid'],'Promotion',net*rule['promotion']//10000)])
        if net>=rule['threshold'] and total:
            recipients.append((seller,'Sales bonus',net*rule['bonus']//10000))
    for person,kind,n in recipients:
        if person and n and val("SELECT count(*) FROM users WHERE id=? AND status='active'",person):
            insert('commissions',id=new('C'),uid=person,order_id=oid,kind=kind,amount=n,status='Pending',created=now())
            notify(person,kind+' · '+money(n)+' pending review after delivery.')
def restore(oid,status):
    order=one('SELECT * FROM orders WHERE id=?'+lock(),oid)
    if order['status'] in ('Cancelled','Refunded'):return
    for i in rows('SELECT * FROM order_items WHERE order_id=? ORDER BY product',oid):
        run('UPDATE products SET stock=stock+? WHERE id=?',i['quantity'],i['product'])
    for c in rows('SELECT * FROM commissions WHERE order_id=?'+lock(),oid):
        if c['status']=='Approved':post(c['uid'],-c['amount'],'Reversal','reverse-'+c['id'])
        run("UPDATE commissions SET status='Reversed' WHERE id=?",c['id'])
    run('UPDATE orders SET status=? WHERE id=?',status,oid)
    notify(order['uid'],oid+' · '+status)
def sync(tid,pid):
    require(re.fullmatch(r'pay_[A-Za-z0-9]+',pid),'Invalid payment ID.')
    tx=one('SELECT * FROM payment_transactions WHERE id=?'+lock(),tid)
    require(tx and (not tx['payment'] or tx['payment']==pid),'Payment mismatch.')
    p=api('payments/'+pid)
    require(p['id']==pid and p['order_id']==tx['gateway'] and p['amount']==tx['amount'] and p['currency']=='INR','Payment mismatch.')
    if tx['status']=='Refunded':return
    if p['status']=='failed' and not tx['payment']:
        run("UPDATE payment_transactions SET status='Failed' WHERE id=?",tid)
        notify(tx['uid'],'Payment failed · '+tid)
        return
    if p['status']=='refunded' and p['amount_refunded']==tx['amount']:
        refunds=api('payments/'+pid+'/refunds')['items']
        r=next((r for r in refunds if r['status']=='processed' and r['amount']==tx['amount'] and r['payment_id']==pid),None)
        require(r,'Full refund is not yet verified.')
        if tx['order_id']:restore(tx['order_id'],'Refunded')
        elif tx['status']=='Successful':post(tx['uid'],-tx['amount'],'Deposit refund','refund-'+tid)
        run("INSERT INTO refunds VALUES(?,?,'Processed',?) ON CONFLICT(tx) DO UPDATE SET status='Processed'",r['id'],tid,now())
        run("UPDATE payment_transactions SET status='Refunded',payment=? WHERE id=?",pid,tid)
        return
    if tx['status']=='Successful':return
    require(p['status']=='captured' and p['captured'] and not p.get('amount_refunded'),'Capture is not confirmed.')
    remote=api('orders/'+tx['gateway'])
    require(remote['status']=='paid' and remote['amount_paid']==tx['amount'] and remote['currency']=='INR','Order is not paid.')
    run("UPDATE payment_transactions SET status='Successful',payment=? WHERE id=?",pid,tid)
    if tx['order_id']:
        oid=tx['order_id']
        require(run("UPDATE orders SET status='Payment confirmed' WHERE id=? AND status='Pending'",oid).rowcount,'Review order status.')
        reward(oid)
        from services.guide import GUIDE,guide_bytes
        if val('SELECT count(*) FROM order_items WHERE order_id=? AND product=?',oid,GUIDE):
            if guide_bytes():
                run("UPDATE orders SET status='Delivered' WHERE id=?",oid)
                notify(tx['uid'],'Your gardening guide is available on your dashboard.')
            else:
                audit('Guide delivery failed '+oid)
                notify(tx['uid'],'Download delayed. Contact support for delivery or a refund. Order '+oid)
        notify(tx['uid'],'Payment confirmed · '+oid)
    else:post(tx['uid'],tx['amount'],'Deposit',tid)
    audit('Verified capture '+tid)
def reconcile(tid):
    t=one('SELECT * FROM payment_transactions WHERE id=?',tid)
    require(t and t['gateway'],'Open checkout before checking payment status.')
    items=api('orders/'+t['gateway']+'/payments')['items']
    require(items,'No payment attempts found.')
    p=next((p for p in items if p['status'] in ('captured','refunded')),items[0])
    sync(tid,p['id'])
def valid(key,body,digest):
    return key and hmac.compare_digest(hmac.digest(key.encode(),body,'sha256').hex(),digest)
@payments.route('/pay/<tid>',methods=['GET','POST'])
@allowed()
def pay(tid):
    t=one('SELECT * FROM payment_transactions WHERE id=? AND uid=?',tid,uid())
    if not t:abort(404)
    if request.method=='POST':
        require('check' in request.form,'Use the payment verification endpoint.')
        reconcile(tid)
        return redirect('/pay/'+tid)
    return render_template('pay.html',t=t,key=app.config['RZ_ID'])
@payments.post('/webhook/razorpay')
@csrf.exempt
def hook():
    raw=request.get_data()
    if not valid(app.config['RZ_HOOK'],raw,request.headers.get('X-Razorpay-Signature','')):abort(403)
    e=request.get_json()
    eid=hashlib.sha256(raw).hexdigest()
    if not run('INSERT INTO payment_webhooks VALUES(?,?,?) ON CONFLICT DO NOTHING',eid,e['event'],now()).rowcount:return '',204
    if e['event'] in ('payment.captured','payment.failed','refund.processed'):
        payload=e['payload']
        if 'payment' in payload:p=payload['payment']['entity']
        else:p=api('payments/'+payload['refund']['entity']['payment_id'])
        tid=val('SELECT id FROM payment_transactions WHERE gateway=?',p['order_id'])
        require(tid,'Unknown order.')
        sync(tid,p['id'])
    return '',204

@payments.post('/webhook/razorpayx')
@csrf.exempt
def payout_hook():
    from services import payouts
    raw=request.get_data()
    if not payouts.enabled() or not valid(app.config['X_HOOK'],raw,request.headers.get('X-Razorpay-Signature','')):abort(403)
    e=request.get_json()
    if not e['event'].startswith('payout.'):return '',204
    key='x-'+hashlib.sha256(raw).hexdigest()
    if not run('INSERT INTO payment_webhooks VALUES(?,?,?) ON CONFLICT DO NOTHING',key,e['event'],now()).rowcount:return '',204
    p=e['payload']['payout']['entity']
    payouts.reconcile(p['reference_id'],p['id'])
    return '',204
