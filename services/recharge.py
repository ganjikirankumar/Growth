"""Manual review for purchase-only store credit. Never touches the simulated ledger."""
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
    insert('purchase_credit_entries',uid=user,ref=ref,amount=n,kind=kind,created=now())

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
            state=('Refunded' if refunds==r['amount'] else 'Partial refund') if refunds else 'Pending approval'
            run('UPDATE purchase_recharges SET payment=?,method=?,state=?,refunded=?,updated=? WHERE ref=?',
                payment,obj.get('method','Razorpay'),state,refunds,now(),r['ref'])
            if refunds:run("UPDATE guide_events SET outcome='matched' WHERE payment=? AND kind='refund.processed'",payment)
            for owner in rows("SELECT id FROM users WHERE role='owner' AND status='active'"):
                notify(owner['id'],'Recharge '+r['ref']+' · '+state)
    audit('Recharge '+r['ref']+' '+state)
    notify(r['uid'],'Recharge '+r['ref']+' · '+state)
    return True

def show(admin=False):
    sql='SELECT r.*,u.name FROM purchase_recharges r JOIN users u ON r.uid=u.id'
    data=rows(sql+' ORDER BY r.created DESC') if admin else rows(sql+' WHERE r.uid=? ORDER BY r.created DESC',uid())
    return render_template('recharges.html',admin=admin,requests=data,available=enabled(),credit=balance(),
        entries=[] if admin else rows('SELECT * FROM purchase_credit_entries WHERE uid=? ORDER BY created DESC',uid()))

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
    return go('/recharge' if uid()==r['uid'] else '/admin/recharge-requests','Checked with Razorpay. Captured payments require owner approval.')

@recharge.post('/admin/recharge-requests/<ref>')
@allowed('owner')
def decide(ref):
    r=one('SELECT * FROM purchase_recharges WHERE ref=?'+lock(),ref)
    require(r and r['state']=='Pending approval' and r['payment'] and not r['refunded'] and r['uid']!=uid(),'Request already reviewed or ineligible.')
    require(check_password_hash(g.user['password'],request.form.get('password','')[:129]),'Check your owner password.')
    action=field('action')
    reason=field('reason',240,True)
    if action=='approve':
        require(enabled(),'Approval is paused.')
        p=commerce.provider('payments/'+r['payment'])
        require(p.get('order_id')==r['provider_order'] and p.get('id')==r['payment'] and p.get('currency')=='INR'
            and p.get('amount')==r['amount'] and p.get('captured') is True and p.get('status')=='captured'
            and p.get('amount_refunded')==0,'Capture could not be confirmed or a refund exists.')
        require(not commerce.provider('payments/'+r['payment']+'/refunds')['items'],'Check refund records first.')
        require(one("SELECT id FROM users WHERE id=? AND status='active'"+lock(),r['uid']),'Inactive member.')
        entry(r['uid'],ref,r['amount'],'Approval')
        state='Approved'
    else:
        require(action=='reject' and reason,'Enter a rejection reason.')
        state='Refund required'
    run('UPDATE purchase_recharges SET state=?,reason=?,reviewer=?,updated=? WHERE ref=?',state,reason,uid(),now(),ref)
    audit('Recharge '+ref+' '+state)
    notify(r['uid'],'Recharge '+ref+' · '+state+' '+reason)
    return go('/admin/recharge-requests',state+'. '+('Issue the refund in Razorpay and check status.' if action=='reject' else 'Purchase credit posted.'))

def spend(row):
    require(row['uid']==uid() and row['state']=='pending' and enabled() and balance()>=row['amount'],'Insufficient purchase credit or checkout unavailable.')
    require(not one('SELECT ref FROM checkout_bindings WHERE ref=?',row['ref']),'Use the existing Razorpay order.')
    entry(uid(),row['ref'],-row['amount'],'Purchase')
    run("UPDATE hosted_sales SET state='paid',method='Purchase credit',payment=?,paid_at=?,updated=? WHERE ref=?",'credit_'+row['ref'],now(),now(),row['ref'])
    audit('Purchase credit spent '+row['ref'])
    notify(uid(),'Purchase confirmed '+row['ref'])
    return redirect('/purchases')