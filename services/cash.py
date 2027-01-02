"""Manual disbursements of approved sale earnings. No transfer API."""
from models import *
from werkzeug.security import check_password_hash

def active():
    return app.config.get('CASH_REQUESTS') and not app.config.get('AUTO_PAYOUT')

def balance(user):
    earned=val("""SELECT sum(e.amount) FROM sale_earnings e JOIN hosted_sales s ON s.ref=e.sale
        JOIN users b ON b.id=s.uid WHERE e.uid=? AND b.sponsor=e.uid AND b.id<>e.uid
        AND s.state='paid' AND substr(s.payment,1,4)='pay_' AND s.paid_at IS NOT NULL
        AND EXISTS (SELECT 1 FROM shipments h WHERE h.ref=s.ref AND h.stage='Delivered') AND NOT EXISTS (SELECT 1 FROM refund_requests f WHERE f.ref=s.ref) AND s.refunded=0 AND e.amount<=s.amount""",user)
    held=val("SELECT sum(amount) FROM cash_requests WHERE uid=? AND status IN ('Pending','Under review','Approved')",user)
    paid=val("SELECT sum(amount) FROM cash_requests WHERE uid=? AND status='Paid'",user)
    return dict(available=max(0,earned-paid-held),held=held,paid=paid,earned=earned)

def destination(user,dest):
    return one("""SELECT * FROM verification_requests WHERE uid=? AND id=? AND status='Verified'
        AND substr(id,1,4)='REAL' AND kind IN ('Bank','UPI') AND EXISTS
        (SELECT 1 FROM verification_requests WHERE uid=? AND status='Verified' AND substr(id,1,4)='REAL' AND kind='Identity')""",user,dest,user)

def validate(n,dest):
    require(active() and g.user['role']=='member' and not g.user['email'].endswith('@sandbox.invalid'),'Member account required.')
    require(int(g.cfg.get('minimum',100))*100<=n<=int(g.cfg.get('maximum',25000))*100 and n>0,'Check the withdrawal limits.')
    require(destination(uid(),dest),'Verify identity and payment details first.')
    b=balance(uid())
    require(not b['held'] and n<=b['available'],'Insufficient earnings or another request is open.')

def submit(n,dest):
    one('SELECT id FROM users WHERE id=?'+lock(),uid())
    validate(n,dest)
    key=new('C')
    insert('cash_requests',id=key,uid=uid(),destination=dest,amount=n,status='Pending',created=now(),updated=now())
    for owner in rows("SELECT id FROM users WHERE role='owner' AND status='active'"):
        notify(owner['id'],'New manual withdrawal '+key+'. Review under Admin > Withdrawals.')
    audit('Reserved verified earnings '+key)
    return go('/withdraw','Request sent. Your amount is reserved.')

def customer():
    if request.method=='POST':
        from routes.auth import challenge
        n=number('amount',1,100000000,100)
        dest=field('destination')
        validate(n,dest)
        return challenge(g.user['email'],'withdrawal',[uid(),g.user['version'],[n,dest,'real']])
    return render_template('cash.html',admin=False,section='withdraw',b=balance(uid()),
        destinations=rows("SELECT id,label FROM verification_requests WHERE uid=? AND substr(id,1,4)='REAL' AND kind IN ('Bank','UPI') AND status='Verified'",uid()),
        identity=val("SELECT count(*) FROM verification_requests WHERE uid=? AND substr(id,1,4)='REAL' AND kind='Identity' AND status='Verified'",uid()),
        items=rows('SELECT * FROM cash_requests WHERE uid=? ORDER BY created DESC',uid()))

def manage():
    require(active(),'Manual withdrawals unavailable.')
    if request.method=='POST':
        require(check_password_hash(g.user['password'],request.form.get('password','')[:129]),'Check administrator password.')
        action=field('action')
        key=field('id')
        if action=='award':
            sale=one("SELECT * FROM hosted_sales WHERE ref=?"+lock(),key)
            require(sale and sale['state']=='paid' and not sale['asset'] and sale['paid_at'] and sale['payment'] and sale['payment'].startswith('pay_') and not sale['refunded'],'Verified physical sale required.')
            require(val('SELECT stage FROM shipments WHERE ref=?'+lock(),key)=='Delivered' and not one('SELECT ref FROM refund_requests WHERE ref=?',key),'Delivery required with no refund request.')
            sponsor=val('SELECT sponsor FROM users WHERE id=?',sale['uid'])
            require(sponsor and sponsor not in (uid(),sale['uid']) and sale['uid']!=uid() and one("SELECT id FROM users WHERE id=? AND role='member' AND status='active'",sponsor),'Eligible independent sponsor required.')
            require(not one('SELECT sale FROM sale_earnings WHERE sale=?',key) and field('member')==sponsor and request.form.get('confirmed')=='yes','Confirm the eligible sponsor. One award per sale.')
            n=number('amount',1,sale['amount']-(sale['fee'] or 0),100)
            insert('sale_earnings',sale=key,uid=sponsor,amount=n,reviewer=uid(),created=now())
            notify(sponsor,'Verified sales earnings credited: '+money(n))
            audit('Approved sale earnings '+key+' '+sponsor+' '+str(n))
            return go('/admin/cash','Verified earnings credited.')
        r=one('SELECT * FROM cash_requests WHERE id=?'+lock(),key)
        require(r and r['uid']!=uid() and action in {'Pending':['Under review','Rejected'],'Under review':['Approved','Rejected'],'Approved':['Paid','Rejected']}.get(r['status'],[]),'Review unavailable.')
        user=r['uid']
        person=one('SELECT status FROM users WHERE id=?'+lock(),user)
        reason=ref=None
        if action=='Rejected':
            require(request.form.get('unpaid')=='yes','Confirm no transfer was made.')
            reason=field('reason',200)
        else:
            rows('SELECT s.ref FROM hosted_sales s JOIN sale_earnings e ON e.sale=s.ref WHERE e.uid=? ORDER BY s.ref'+lock(),user)
            b=balance(user)
            require(person['status']=='active' and destination(user,r['destination']) and b['earned']>=b['held']+b['paid'],'Recheck earnings and verified account.')
            if action=='Paid':
                ref=field('reference',64).upper()
                require(r['reviewer']==uid() and re.fullmatch('[A-Z0-9-]{6,64}',ref) and not val('SELECT count(*) FROM cash_requests WHERE reference=?',ref),'Check unique transfer reference and reviewer.')
                require(request.form.get('sent')=='yes' and number('net',1,100000000,100)==r['amount'],'Confirm exact completed transfer.')
        run('UPDATE cash_requests SET status=?,reviewer=?,reason=?,reference=?,updated=? WHERE id=?',action,uid(),reason,ref,now(),key)
        notify(user,'Withdrawal '+key+' · '+action)
        audit('Manual withdrawal '+key+' '+action)
        return go('/admin/cash','Status saved. Growth does not send money.')
    items=rows('SELECT c.*,u.name FROM cash_requests c JOIN users u ON c.uid=u.id ORDER BY c.created DESC')
    for r in items:
        if r['status']=='Approved' and r['reviewer']==uid() and r['id']==request.args.get('details'):
            dest=destination(r['uid'],r['destination'])
            b=balance(r['uid'])
            require(dest and b['earned']>=b['paid']+b['held'] and val('SELECT status FROM users WHERE id=?',r['uid'])=='active','Stop and review eligibility.')
            r['details']=unseal(dest['payload'])
            audit('Viewed manual payout details '+r['id'])
    offers=rows("""SELECT s.ref,s.title,s.amount,b.sponsor FROM hosted_sales s JOIN users b ON b.id=s.uid JOIN users u ON u.id=b.sponsor JOIN shipments h ON h.ref=s.ref
        WHERE s.state='paid' AND substr(s.payment,1,4)='pay_' AND s.paid_at IS NOT NULL AND s.refunded=0 AND s.asset IS NULL AND h.stage='Delivered'
        AND u.id<>b.id AND u.role='member' AND u.status='active' AND u.id<>? AND b.id<>?
        AND NOT EXISTS(SELECT 1 FROM sale_earnings e WHERE e.sale=s.ref)
        AND NOT EXISTS(SELECT 1 FROM refund_requests f WHERE f.ref=s.ref)""",uid(),uid())
    return render_template('cash.html',admin=True,items=items,offers=offers)
