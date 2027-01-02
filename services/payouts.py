"""Payout reconciliation for transfers authorized separately in RazorpayX."""
from urllib.request import Request,urlopen
import json,base64,re
from flask import current_app as app
from models import require,one,run,lock,unseal,post,notify,audit,Problem

def enabled():
    cfg=app.config
    prefix='rzp_live_' if cfg['LIVE'] else 'rzp_test_'
    return bool(cfg['X_ID'].startswith(prefix) and cfg['X_SECRET'] and cfg['X_HOOK'])

def automatic():
    return enabled() and app.config['AUTO_PAYOUT'] and bool(app.config['X_ACCOUNT'])

def fetch(path,body=None,key=None):
    require(enabled(),'Payout verification is not configured.')
    auth=base64.b64encode((app.config['X_ID']+':'+app.config['X_SECRET']).encode()).decode()
    req=Request('https://api.razorpay.com/v1/'+path,headers={'Authorization':'Basic '+auth})
    if body:
        req.data=json.dumps(body).encode()
        req.add_header('Content-Type','application/json')
        req.add_header('X-Payout-Idempotency',key)
    try:
        with urlopen(req,timeout=10) as r:return json.load(r)
    except Exception:raise Problem('Unable to verify transfer. Check RazorpayX before taking further action.')

def reconcile(wid,pid):
    require(re.fullmatch('pout_[A-Za-z0-9]+',pid),'Invalid payout reference.')
    w=one('SELECT * FROM withdrawals WHERE id=?'+lock(),wid)
    require(not one('SELECT id FROM manual_withdrawals WHERE id=?',wid),'This request is handled manually.')
    require(w and w['status'] in ('Approved','Processing','Completed','Reversed','Failed'),'Request has not been approved.')
    require(not w['reference'] or w['reference']==pid,'Another transfer is linked.')
    if w['status'] in ('Reversed','Failed'):return
    p=fetch('payouts/'+pid)
    require(p.get('id')==pid and p.get('reference_id')==wid and p.get('currency')=='INR'
            and p.get('amount')==w['amount']-w['fee'],'Payout details do not match the withdrawal.')
    fund=p.get('fund_account_id','')
    require(re.fullmatch('fa_[A-Za-z0-9]+',fund),'Missing payout destination.')
    check_destination(w,fund)
    apply_status(w,p)

def check_destination(w,fund):
    require(re.fullmatch('fa_[A-Za-z0-9]+',fund),'Enter a valid provider fund account ID.')
    dest=one("SELECT * FROM verification_requests WHERE id=? AND uid=? AND status='Verified'",w['destination'],w['uid'])
    require(dest and dest['kind'] in ('Bank','UPI'),'Verified bank or UPI details required.')
    info=unseal(dest['payload'])
    remote=fetch('fund_accounts/'+fund)
    require(remote.get('id')==fund,'Destination mismatch.')
    if dest['kind']=='Bank':
        bank=remote.get('bank_account') or {}
        require(bank.get('account_number')==info['account'] and bank.get('ifsc')==info['ifsc'],'Bank account mismatch.')
    else:
        require((remote.get('vpa') or {}).get('address','').lower()==info['upi'].lower(),'UPI mismatch.')
def queue(w,fund):
    from models import insert,now
    check_destination(w,fund)
    insert('payout_jobs',id=w['id'],fund=fund,created=now())

def process():
    from models import rows,now,summary,db,settings
    if not automatic() or (settings().get('environment')=='live')!=app.config['LIVE']:return
    jobs=rows("""SELECT j.id FROM payout_jobs j JOIN withdrawals w ON w.id=j.id
        WHERE w.status='Approved' AND w.reference IS NULL AND j.attempted IS NULL ORDER BY j.created""")
    for job in jobs:
        w=one("SELECT * FROM withdrawals WHERE id=? AND status='Approved' AND reference IS NULL"+lock(),job['id'])
        if not w:continue
        record=one('SELECT * FROM payout_jobs WHERE id=? AND attempted IS NULL'+lock(),w['id'])
        if not record:continue
        fund=record['fund']
        if summary(w['uid'])['balance']<0 or not one("SELECT id FROM users WHERE id=? AND status='active'",w['uid']):continue
        check_destination(w,fund)
        kind=one('SELECT kind FROM verification_requests WHERE id=?',w['destination'])['kind']
        run('UPDATE payout_jobs SET attempted=? WHERE id=?',now(),w['id'])
        run("UPDATE withdrawals SET status='Processing' WHERE id=?",w['id'])
        audit('Payout dispatch reserved '+w['id'])
        # Persist before contacting the provider. Ambiguous responses require reconciliation.
        db().commit()
        payload=dict(account_number=app.config['X_ACCOUNT'],fund_account_id=fund,amount=w['amount']-w['fee'],
            currency='INR',mode='UPI' if kind=='UPI' else 'IMPS',purpose='payout',reference_id=w['id'],queue_if_low_balance=False)
        response=fetch('payouts',payload,'growth-'+w['id'])
        reconcile(w['id'],response.get('id',''))
        db().commit()

def apply_status(w,p):
    wid,pid=w['id'],p['id']
    status=p.get('status')
    if w['status']=='Completed' and status!='reversed':return
    if status in ('failed','rejected','cancelled','reversed'):
        state='Reversed' if status=='reversed' else 'Failed'
        post(w['uid'],w['amount'],'Release','release-'+wid)
    elif status=='processed':state='Completed'
    elif status in ('processing','pending','queued'):state='Processing'
    else:raise Problem('Unknown provider status. Reconcile manually.')
    if state==w['status'] and w['reference']==pid:return
    run('UPDATE withdrawals SET status=?,reference=? WHERE id=?',state,pid,wid)
    notify(w['uid'],wid+' · '+state+' · '+pid)
    audit('Provider verified payout '+wid+' '+state)
