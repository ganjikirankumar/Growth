"""Automatic credit for purchase-only store credit. Never touches the simulated ledger."""
import hmac
from flask import Blueprint
from werkzeug.security import check_password_hash
from models import *
from services import commerce
from services.commerce import credentials,remote_event

recharge=Blueprint('recharge',__name__)

def enabled():
    from services.hosted import ready
    return os.getenv('GROWTH_PURCHASE_WALLET_APPROVED')=='yes' and credentials() and ready()

def balance():
    return val('SELECT SUM(amount) FROM purchase_credit_entries WHERE uid=?',uid())

def entry(user,ref,n,kind):
    one('SELECT id FROM users WHERE id=?'+lock(),user)
    before=val('SELECT SUM(amount) FROM purchase_credit_entries WHERE uid=?',user)
    insert('purchase_credit_entries',uid=user,ref=ref,amount=n,kind=kind,created=now())
    insert('credit_snapshots',ref=ref,before_paise=before,after_paise=before+n)

def handle(obj,status,payment,refunds):
    # Called only after signed notification or authenticated provider fetch and event deduplication.
    if status=='processed':
        r=one('SELECT * FROM purchase_recharges WHERE payment=?'+lock(),payment)
        if not r:return None
        if refunds>r['amount']:return False
        if one('SELECT ref FROM purchase_credit_entries WHERE ref=?',r['ref']):
            one('SELECT id FROM users WHERE id=?'+lock(),r['uid'])
            entry(r['uid'],obj['id'],-obj['amount'],'Refund')
        state='Refunded' if refunds==r['amount'] else 'Partial refund'
        run('UPDATE purchase_recharges SET state=?,refunded=?,updated=? WHERE ref=?',state,refunds,now(),r['ref'])
    else:
        order=obj.get('order_id')
        if not isinstance(order,str):return None
        r=one('SELECT * FROM purchase_recharges WHERE provider_order=?'+lock(),order)
        if not r:return None
        if r['payment'] or obj['amount']!=r['amount'] or refunds>r['amount']:return False
        if status=='failed':
            state='Failed'
            run('UPDATE purchase_recharges SET state=?,updated=? WHERE ref=?',state,now(),r['ref'])
        else:
            if obj.get('amount_refunded',0)>refunds:abort(409)
            state=('Refunded' if refunds==r['amount'] else 'Partial refund') if refunds else 'Refund required'
            if not refunds and not r['reason'] and status=='captured' and enabled() and one("SELECT id FROM users WHERE id=? AND status='active' AND role='member'"+lock(),r['uid']):
                entry(r['uid'],r['ref'],r['amount'],'Approval')
                state='Approved'
            run('UPDATE purchase_recharges SET payment=?,method=?,state=?,refunded=?,updated=? WHERE ref=?',
                payment,obj.get('method','Razorpay'),state,refunds,now(),r['ref'])
            if refunds:run("UPDATE guide_events SET outcome='matched' WHERE payment=? AND kind='refund.processed'",payment)
            for owner in rows("SELECT id FROM users WHERE role='owner' AND status='active'"):
                notify(owner['id'],'Recharge '+r['ref']+' · '+state)
    insert('recharge_events',event=obj['id'],ref=r['ref'],kind=status,fee=obj.get('fee'),tax=obj.get('tax'),created=now())
    audit('Recharge '+r['ref']+' '+state)
    notify(r['uid'],'Recharge '+r['ref']+' · '+state)
    return True

def history(admin=False):
    sql="""SELECT r.*,u.name,e.fee,e.tax,e.created captured_at,c.before_paise,c.after_paise
        FROM purchase_recharges r JOIN users u ON r.uid=u.id
        LEFT JOIN credit_snapshots c ON c.ref=r.ref
        LEFT JOIN recharge_events e ON e.event=r.payment AND e.kind='captured'"""
    return rows(sql+' ORDER BY r.created DESC') if admin else rows(sql+' WHERE r.uid=? ORDER BY r.created DESC',uid())

def summary_data(data):
    paid=[r for r in data if r['payment']]
    return dict(total=sum(r['amount'] for r in paid),today=sum(r['amount'] for r in paid if (r['captured_at'] or r['updated'])[:10]==now()[:10]),
        refunds=sum(r['refunded'] for r in paid),success=sum(r['state']=='Approved' for r in data),
        pending=sum(r['state']=='Awaiting payment' for r in data),failed=sum(r['state']=='Failed' and not r['reason'] for r in data))

@recharge.app_context_processor
def wallet_context():
    if request.path!='/wallet' or not g.get('user'):return {}
    data=history()
    for r in data:r['label']=label(r)
    return dict(wallet_stats=summary_data(data),latest_recharges=data[:5])

def label(r):
    return 'Cancelled' if r['state']=='Failed' and r['reason'] else {'Approved':'Successful','Awaiting payment':'Pending'}.get(r['state'],r['state'])

def show(admin=False):
    data=history(admin)
    totals=summary_data(data)
    for r in data:
        r['label']=label(r)
    if admin:
        q=request.args.get('q','').lower().strip()
        state=request.args.get('status','')
        data=[r for r in data if (not state or r['label']==state) and q in ' '.join(map(str,r.values())).lower()
            and request.args.get('start','')<=r['created'][:10]<=(request.args.get('end') or '9999')]
    return render_template('recharges.html',admin=admin,requests=data,available=enabled(),credit=balance(),stats=totals,
        balances=rows("SELECT u.name,u.id,coalesce(sum(e.amount),0) amount FROM users u LEFT JOIN purchase_credit_entries e ON e.uid=u.id WHERE u.role='member' GROUP BY u.id,u.name ORDER BY u.name") if admin else [],
        batches=rows('SELECT * FROM merchant_batches ORDER BY processed DESC LIMIT 100') if admin else [],
        logs=rows("SELECT * FROM audit_logs WHERE lower(action) LIKE ? ORDER BY created DESC LIMIT 100",'%recharge%') if admin else [],
        events=rows('SELECT * FROM recharge_events ORDER BY created DESC LIMIT 100') if admin else [],
        entries=[] if admin else rows('SELECT e.*,s.before_paise,s.after_paise FROM purchase_credit_entries e LEFT JOIN credit_snapshots s ON s.ref=e.ref WHERE uid=? ORDER BY created DESC',uid()))

@recharge.post('/recharge/<ref>/cancel')
@allowed('member')
def cancel_recharge(ref):
    r=one("SELECT * FROM purchase_recharges WHERE uid=? AND ref=? AND state='Awaiting payment'"+lock(),uid(),ref)
    require(r,'Only pending recharges can be cancelled.')
    require(not commerce.provider('orders/'+r['provider_order']+'/payments')['items'],'Check payment status before cancelling.')
    run("UPDATE purchase_recharges SET state='Failed',reason='Cancelled by member',updated=? WHERE ref=?",now(),ref)
    audit('Cancelled recharge '+ref)
    return redirect('/recharge')

@recharge.get('/admin/recharge-requests')
@allowed('owner','finance')
def queue():return show(True)

@recharge.route('/recharge',methods=['GET','POST'])
@allowed()
def customer():
    if request.method=='GET':return show()
    require(enabled() and g.user['role']=='member','Recharge unavailable.')
    amount=number('amount',10000,5000000,100)
    one('SELECT id FROM users WHERE id=?'+lock(),uid())
    r=one("SELECT * FROM purchase_recharges WHERE uid=? AND state='Awaiting payment' AND created>? ORDER BY created DESC LIMIT 1",uid(),now(1800))
    if r:
        require(amount==r['amount'],'Check your recent unpaid request before changing the amount.')
        ref,order=r['ref'],r['provider_order']
    else:
        ref=new('RC')
        result=commerce.provider('orders',dict(receipt=ref,amount=amount,currency='INR',notes={'purpose':'purchase_credit','recharge':ref}))
        order=result.get('id','')
        require(re.fullmatch('order_[A-Za-z0-9]+',order) and result.get('receipt')==ref and result.get('amount')==amount and result.get('currency')=='INR','Provider order mismatch.')
        insert('purchase_recharges',ref=ref,uid=uid(),amount=amount,provider_order=order,state='Awaiting payment',created=now(),updated=now())
        audit('Created recharge '+ref)
    return render_template('recharge_pay.html',ref=ref,amount=amount,order=order,key=app.config['RZ_ID'])

@recharge.post('/recharge/<ref>/check')
@allowed()
def check(ref):
    r=one('SELECT * FROM purchase_recharges WHERE ref=?',ref)
    require(r and (r['uid']==uid() or g.user['role'] in ('owner','finance')),'Unknown recharge.')
    order=r['provider_order']
    if 'razorpay_signature' in request.form:
        pid=field('razorpay_payment_id',80)
        sig=field('razorpay_signature',64)
        require(field('razorpay_order_id')==order and re.fullmatch('pay_[A-Za-z0-9]+',pid) and re.fullmatch('[a-f0-9]{64}',sig)
            and hmac.compare_digest(sig,hmac.digest(app.config['RZ_SECRET'].encode(),(order+'|'+pid).encode(),'sha256').hex()),'Payment signature mismatch.')
        payment=commerce.provider('payments/'+pid)
        require(payment.get('id')==pid,'Incorrect payment.')
        items=[payment]
    else:items=commerce.provider('orders/'+order+'/payments')['items']
    for obj in items:
        require(obj.get('order_id')==order,'Incorrect order.')
        remote_event(obj)
    state=val('SELECT state FROM purchase_recharges WHERE ref=?',ref)
    if request.form.get('poll')=='yes':return {'state':state}
    if state=='Approved' and uid()==r['uid']:return go('/recharge','Recharge successful.')
    return go('/recharge' if uid()==r['uid'] else '/admin/recharge-requests','Checked with Razorpay. Eligible payments are credited automatically.')

@recharge.post('/admin/recharge-requests/<ref>')
@allowed('owner')
def decide(ref):
    r=one('SELECT * FROM purchase_recharges WHERE ref=?'+lock(),ref)
    require(r and r['state']=='Pending approval' and r['payment'] and not r['refunded'] and r['uid']!=uid(),'Request already reviewed or ineligible.')
    require(check_password_hash(g.user['password'],request.form.get('password','')[:129]),'Check your owner password.')
    action=field('action')
    reason=field('reason',240,True)
    require(action=='reject' and reason,'Only refund flagging is available.')
    state='Refund required'
    run('UPDATE purchase_recharges SET state=?,reason=?,reviewer=?,updated=? WHERE ref=?',state,reason,uid(),now(),ref)
    audit('Recharge '+ref+' '+state)
    notify(r['uid'],'Recharge '+ref+' · '+state+' '+reason)
    return go('/admin/recharge-requests','Issue the refund in Razorpay and check status.')

def spend(row):
    require(row['uid']==uid() and row['state']=='pending' and enabled() and balance()>=row['amount'],'Insufficient purchase credit or checkout unavailable.')
    require(not one('SELECT ref FROM checkout_bindings WHERE ref=?',row['ref']),'Use the existing Razorpay order.')
    entry(uid(),row['ref'],-row['amount'],'Purchase')
    run("UPDATE hosted_sales SET state='paid',method='Purchase credit',payment=?,paid_at=?,updated=? WHERE ref=?",'credit_'+row['ref'],now(),now(),row['ref'])
    audit('Purchase credit spent '+row['ref'])
    notify(uid(),'Purchase confirmed '+row['ref'])
    return redirect('/purchases')

def reconcile_pending():
    if not enabled():return
    if pg() and not val('SELECT pg_try_advisory_xact_lock(11904827)'):return
    for r in rows("""SELECT ref,provider_order FROM purchase_recharges WHERE payment IS NULL AND state IN ('Awaiting payment','Failed')
                     AND created>? AND updated<? ORDER BY updated LIMIT 10""",now(172800),now(120)):
        for obj in commerce.provider('orders/'+r['provider_order']+'/payments')['items']:
            if obj.get('order_id')==r['provider_order']:remote_event(obj)
        run('UPDATE purchase_recharges SET updated=? WHERE ref=? AND payment IS NULL',now(),r['ref'])
    db().commit()
