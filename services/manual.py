"""Record transfers made by the owner outside Growth. Never initiates a payment."""
import re
from flask import current_app as app,request,render_template
from werkzeug.security import check_password_hash
from models import (audit,field,g,go,insert,lock,now,notify,one,post,require,run,
                    summary,uid,unseal,val,number)
from services import payouts

def available():
    return (not app.config['LIVE'] or app.config.get('MANUAL_EARNINGS_APPROVED') is True) and not payouts.enabled() and not app.config.get('AUTO_PAYOUT')

def review(wid):
    require(available(),'Manual review is unavailable in provider payout mode.')
    w=one('SELECT * FROM withdrawals WHERE id=?'+lock(),wid)
    require(w and w['uid']!=uid() and not w['reference'] and w['status'] in ('Under review','Processing'),'This request cannot be paid manually.')
    require(not one('SELECT id FROM payout_jobs WHERE id=?',wid),'Already queued for a provider transfer.')
    env='live' if app.config['LIVE'] else 'sandbox'
    record=one('SELECT * FROM manual_withdrawals WHERE id=?',wid)
    if w['status']=='Processing':
        require(record and record['operator']==uid() and record['environment']==env and not record['finished'],'Another operator or provider controls this request.')
    else:
        require(not record,'This request has already been claimed.')
    action=field('action') if request.method=='POST' else ''
    person=one('SELECT id,name,status FROM users WHERE id=?'+lock(),w['uid'])
    dest=one("SELECT * FROM verification_requests WHERE uid=? AND id=? AND kind IN ('Bank','UPI') AND status='Verified'",w['uid'],w['destination'])
    valid=bool(person and person['status']=='active' and dest and dest['payload']
        and val("SELECT count(*) FROM verification_requests WHERE uid=? AND kind='Identity' AND status='Verified'",w['uid'])
        and val("SELECT amount FROM wallet_ledger WHERE uid=? AND kind='Hold' AND ref=?",w['uid'],wid)==-w['amount']
        and 0<=w['fee']<w['amount'] and summary(w['uid'])['balance']>=0 and summary(w['uid'])['earned']>=0)
    if action=='paid':require(valid,'Eligibility changed. Review the account first.')
    if action in ('paid','unpaid'):
        require(record and request.form.get('confirmed')=='yes','Confirm the transfer outcome first.')
        require(check_password_hash(g.user['password'],request.form.get('password','')[:129]),'Re-enter your administrator password.')
        if action=='unpaid':
            reason=field('reason',250)
            insert('withdrawal_decisions',id=wid,reason=reason,reviewer=uid(),created=now())
            post(w['uid'],w['amount'],'Release','release-'+wid)
            run("UPDATE withdrawals SET status='Rejected' WHERE id=?",wid)
            notify(w['uid'],'Withdrawal '+wid+' rejected. '+reason)
        else:
            net=w['amount']-w['fee']
            require(number('net',1,net,100)==net,'Enter the exact net amount.')
            ref=field('reference',40).upper()
            require(re.fullmatch('[A-Z0-9]{8,40}',ref),'Enter an 8-40 character bank or UPI transfer reference.')
            if env=='sandbox':ref='TEST-'+ref
            require(not val('SELECT count(*) FROM withdrawals WHERE reference=?',ref),'This reference has already been recorded.')
            require(run('UPDATE manual_withdrawals SET transfer_ref=? WHERE id=? AND NOT EXISTS (SELECT 1 FROM manual_withdrawals WHERE transfer_ref=?)',ref,wid,ref).rowcount,'Duplicate transfer reference.')
            run("UPDATE withdrawals SET status='Completed',reference=? WHERE id=?",ref,wid)
            notify(w['uid'],('Test only. ' if env=='sandbox' else '')+'Admin recorded payment for '+wid+'. Reference '+ref)
        run('UPDATE manual_withdrawals SET finished=? WHERE id=?',now(),wid)
        audit('Manual withdrawal '+env+' '+action+' '+wid)
        return go('/admin/withdrawals','Recorded. Growth did not send money.')
    if action:
        require(action=='claim' and valid and not record,'Review the account and verified destination before proceeding.')
        insert('manual_withdrawals',id=wid,operator=uid(),environment=env,started=now())
        run("UPDATE withdrawals SET status='Processing',reviewer=? WHERE id=?",uid(),wid)
        notify(w['uid'],'Admin is processing withdrawal '+wid+'.')
        audit('Manual withdrawal claimed '+env+' '+wid)
        return go('/admin/withdrawals/'+wid,'Request reserved. No money has been sent.')
    details=None
    if valid and record:
        details=unseal(dest['payload'])
        audit('Manual withdrawal destination viewed '+wid)
    return render_template('manual.html',w=w,person=person,dest=dest,details=details,claimed=record,valid=valid)
