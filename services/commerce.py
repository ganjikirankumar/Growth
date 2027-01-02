"""Verified Razorpay orders, shipping and reconciliation for the real store only."""
import hmac,os,re
from functools import lru_cache
from flask import current_app as app,Blueprint,request,render_template,redirect
from werkzeug.security import check_password_hash
from models import allowed,require,uid,one,val,rows,run,now,field,audit,notify,new,insert,lock,go,unseal,g,pg,Problem
from services.payments import api
commerce=Blueprint('commerce',__name__)

def credentials():
    return bool(app.config['RZ_ID'].startswith('rzp_live_') and app.config['RZ_SECRET'] and
                (app.testing or (pg() and app.config['PRODUCTION'])))

def provider(path,data=None):
    require(credentials(),'Live product API unavailable.')
    return api(path,data,store=True)

@lru_cache(maxsize=1)
def probe():
    try:
        obj=provider('orders?count=1')
        return isinstance(obj,dict) and isinstance(obj.get('items'),list)
    except Problem:return False

def opened():
    return os.getenv('GROWTH_PUBLIC_CHECKOUT')=='enabled' and (app.testing or (credentials() and probe()))

def destination():
    phone=field('mobile',10)
    pin=field('pin',6)
    require(re.fullmatch('[6-9][0-9]{9}',phone) and re.fullmatch('[1-9][0-9]{5}',pin),'Check Indian mobile and PIN code.')
    parts=[field('recipient',70),phone,field('street',150),field('landmark',60,True),field('city',60),field('district',60),field('state',60),pin]
    return ', '.join(s for s in parts if s)

def bind(row):
    if row['page']!='api:'+row['product']:return None
    order=val('SELECT provider_order FROM checkout_bindings WHERE ref=?',row['ref'])
    if not order:
        data=dict(amount=row['amount'],receipt=row['ref'],currency='INR',notes=dict(growth_order_reference=row['ref'],product=row['product']))
        obj=provider('orders',data)
        require(all(obj.get(k)==data[k] for k in ('amount','receipt','currency')) and re.fullmatch('order_[a-zA-Z0-9]+',obj.get('id','')),'Razorpay order mismatch.')
        order=obj['id']
        insert('checkout_bindings',ref=row['ref'],provider_order=order,created=now())
    return order

def remote_event(obj):
    from services.hosted import process
    state=obj.get('status')
    if state not in ('failed','captured','refunded'):return
    pid=obj.get('id','')
    require(re.fullmatch('pay_[a-zA-Z0-9]+',pid),'Invalid payment ID.')
    if obj.get('amount_refunded') or state=='refunded':
        refunds=provider('payments/'+pid+'/refunds')['items']
        for refund in refunds:
            if refund.get('status')=='processed' and refund.get('payment_id')==pid:
                process(dict(event='refund.processed',payload=dict(refund=dict(entity=refund))))
        if state=='refunded':
            require(obj.get('amount_refunded')==obj.get('amount') and obj.get('captured') is True,'Refund awaiting verification.')
            obj=dict(obj,status='captured')
    process(dict(event='payment.'+obj['status'],payload=dict(payment=dict(entity=obj))))

@commerce.post('/purchases/<ref>/verify')
@allowed()
def verify(ref):
    binding=one('SELECT b.provider_order FROM checkout_bindings b JOIN hosted_sales s ON b.ref=s.ref WHERE b.ref=? AND s.uid=?',ref,uid())
    pid=field('razorpay_payment_id',70)
    sig=field('razorpay_signature',64)
    require(binding and re.fullmatch('pay_[a-zA-Z0-9]+',pid) and binding['provider_order']==field('razorpay_order_id',70) and re.fullmatch('[a-f0-9]{64}',sig),'Invalid checkout fields.')
    expected=hmac.digest(app.config['RZ_SECRET'].encode(),(binding['provider_order']+'|'+pid).encode(),'sha256').hex()
    require(hmac.compare_digest(expected,sig),'Invalid payment signature.')
    obj=provider('payments/'+pid)
    require(obj.get('id')==pid and obj.get('order_id')==binding['provider_order'],'Check the payment reference.')
    remote_event(obj)
    return redirect('/purchases')

@commerce.post('/purchases/<ref>/check')
@allowed()
def reconcile(ref):
    from services.hosted import reference
    row=one('SELECT s.*,b.provider_order FROM hosted_sales s LEFT JOIN checkout_bindings b ON b.ref=s.ref WHERE s.ref=?',ref)
    require(row and (row['uid']==uid() or g.user['role'] in ('owner','finance')),'Unknown order.')
    order=row['provider_order']
    pid=row['payment'] or field('payment',70,True)
    if pid:
        require(re.fullmatch('pay_[A-Za-z0-9]+',pid),'Enter the Razorpay payment ID starting with pay_.')
        payments=[provider('payments/'+pid)]
    else:
        require(order,'Enter the payment ID from your Razorpay receipt.')
        payments=provider('orders/'+order+'/payments')['items']
    for obj in payments:
        require((not pid or obj.get('id')==pid) and (obj.get('order_id')==order if order else reference(obj)==ref),'Payment does not match this order.')
        remote_event(obj)
    audit('Checked Razorpay order '+ref)
    return go('/purchases' if row['uid']==uid() else '/admin/live-sales','Checked Razorpay. Only confirmed amounts are updated.')

STEPS={'':['Packing'],'Packing':['Shipped'],'Shipped':['Out for delivery','Delivered','Returned'],'Out for delivery':['Delivered','Returned'],'Delivered':['Returned'],'Returned':[]}

@commerce.route('/admin/fulfil/<ref>',methods=['GET','POST'])
@allowed('owner')
def fulfil(ref):
    rec=one("SELECT * FROM hosted_sales WHERE ref=? AND state='paid' AND asset IS NULL"+lock(),ref)
    require(rec,'A paid physical order is required.')
    ship=one('SELECT * FROM shipments WHERE ref=?',ref)
    options=STEPS[ship.get('stage','')]
    if request.method=='POST':
        stage=field('stage')
        require(stage in options,'Choose the next shipping step.')
        courier,tracking=ship.get('courier'),ship.get('tracking')
        if stage=='Shipped':
            courier=field('courier',60)
            tracking=field('tracking',70)
        run("""INSERT INTO shipments VALUES(?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET stage=excluded.stage,
                courier=excluded.courier,tracking=excluded.tracking,updated=excluded.updated""",ref,stage,courier,tracking,now())
        insert('shipping_history',id=new(),ref=ref,stage=stage,created=now())
        notify(rec['uid'],ref+' '+stage+' '+(tracking or ''))
        audit('Shipping '+ref+' '+stage)
        return redirect('/admin/fulfil/'+ref)
    audit('Viewed delivery details '+ref)
    return render_template('fulfil.html',sale=rec,destination=unseal(rec['address']),shipment=ship,options=options)

@commerce.post('/admin/refund-request/<ref>')
@allowed('owner')
def refund_request(ref):
    rec=one("SELECT * FROM hosted_sales WHERE ref=? AND state='paid'"+lock(),ref)
    require(rec and rec['uid']!=uid() and check_password_hash(g.user['password'],field('password',129)),'Check the order and owner password.')
    require(not one('SELECT ref FROM refund_requests WHERE ref=?',ref),'Refund already requested.')
    insert('refund_requests',ref=ref,actor=uid(),amount=rec['amount']-rec['refunded'],reason=field('reason',250),created=now())
    if rec['method']=='Purchase credit':
        from services.recharge import entry
        one('SELECT id FROM users WHERE id=?'+lock(),rec['uid'])
        entry(rec['uid'],'return-'+ref,rec['amount'],'Return')
        run("UPDATE hosted_sales SET state='refunded',refunded=amount,updated=? WHERE ref=?",now(),ref)
        audit('Purchase credit returned '+ref)
        notify(rec['uid'],'Purchase credit returned for '+ref)
        return go('/admin/live-sales','Purchase credit returned.')
    audit('Refund review '+ref)
    return go('/admin/live-sales','Request logged. Complete the refund in Razorpay. Only verified refunds change access and totals.')


@commerce.post('/admin/live-sales/reconcile')
@allowed('owner','finance')
def recent():
    from services.hosted import reference
    pending={r['ref'] for r in rows("SELECT ref FROM hosted_sales WHERE state IN ('pending','failed')")}
    matches=0
    if pending:
        items=provider('payments?count=100')['items']
        for obj in sorted(items,key=lambda p:(p.get('status')=='failed',p.get('id',''))):
            ref=reference(obj)
            if not ref and obj.get('order_id'):
                ref=val('SELECT ref FROM checkout_bindings WHERE provider_order=?',obj['order_id'])
            if ref in pending and obj.get('status') in ('captured','failed','refunded'):
                remote_event(obj)
                matches+=1
    audit('Checked recent Razorpay payments '+str(matches))
    return go('/admin/live-sales','Matched '+str(matches)+' recent attempts by order reference. Review exceptions below.')

