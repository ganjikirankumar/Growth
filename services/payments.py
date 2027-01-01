from flask import Blueprint
from urllib.request import Request,urlopen
import hmac
from models import *

payments=Blueprint('payments',__name__)
def api(path,data=None):
    require(gateway(),'Payment gateway is not configured.')
    auth=base64.b64encode((app.config['RZ_ID']+':'+app.config['RZ_SECRET']).encode()).decode()
    req=Request('https://api.razorpay.com/v1/'+path,data=json.dumps(data).encode() if data else None,headers={'Authorization':'Basic '+auth,'Content-Type':'application/json'})
    if path.endswith('/refund') and data:
        req.add_header('X-Refund-Idempotency',data['receipt'])
    try:
        with urlopen(req,timeout=10) as r:return json.load(r)
    except Exception:raise Problem('Gateway unavailable. Check payment history before trying again.')
def start(amount,order=None):
    require(order or not app.config['LIVE'],'Wallet deposits are disabled in live mode.')
    tid=new('T')
    remote=api('orders',dict(amount=amount,currency='INR',receipt=tid))
    require(remote['amount']==amount and remote['currency']=='INR','Gateway order mismatch.')
    insert('payment_transactions',id=tid,uid=uid(),order_id=order,gateway=remote['id'],amount=amount,status='Pending',created=now())
    return redirect('/pay/'+tid)
def reward(oid):
    order=one('SELECT * FROM orders WHERE id=?'+lock(),oid)
    sponsor=val('SELECT sponsor FROM users WHERE id=?',order['uid'])
    rule=one('SELECT * FROM commission_rules WHERE order_id=?',oid)
    seller=rule.get('seller') or sponsor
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
        notify(tx['uid'],'Payment confirmed · '+oid)
    else:post(tx['uid'],tx['amount'],'Deposit',tid)
    audit('Verified capture '+tid)
def reconcile(tid):
    t=one('SELECT * FROM payment_transactions WHERE id=?',tid)
    require(t,'Unknown transaction.')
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
        if 'check' in request.form:reconcile(tid)
        else:
            pid=field('payment')
            require(valid(app.config['RZ_SECRET'],(t['gateway']+'|'+pid).encode(),field('signature')),'Invalid signature.')
            sync(tid,pid)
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
