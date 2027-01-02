import csv
from flask import Blueprint,Response
from models import *
from routes.shop import policies
from routes.member import pdf
from services import payments,manual
from services.payments import sync,reconcile,restore

admin=Blueprint('admin',__name__)
access={'finance':['recharges','reconciliation','referral_flags','payments','withdrawals','ledger','commissions','adjustments','refunds','sales'],'manager':['users','verification','referrals'],'support':['tickets','orders']}
owner=['recovery','activity','products','categories','coupons','banners','announcements','administrators','settings','audit']
queries={
'activity':"SELECT uid AS member_id,event,created FROM login_history WHERE uid IS NOT NULL",
'recovery':"""SELECT r.id,r.uid,m.username,
 r.status,r.expires,
 r.reviewer,r.review_ref,r.created FROM recovery_requests r JOIN mobile_accounts m ON m.uid=r.uid""",
'users':"""SELECT u.id,m.username,u.name,u.mobile,
 CASE WHEN m.verified_at IS NULL THEN 'Unverified' ELSE 'Verified' END AS mobile_status,
 u.created,(SELECT max(h.created) FROM login_history h WHERE h.uid=u.id AND h.event='Signed in') AS last_login,
 u.code,u.sponsor,u.status,u.role,CASE WHEN substr(u.email,-8)='.invalid' THEN NULL ELSE u.email END AS email
 FROM users u LEFT JOIN mobile_accounts m ON m.uid=u.id AND m.mobile=u.mobile""",
'products':'SELECT * FROM products',
'categories':'SELECT name FROM product_categories',
'orders':'SELECT * FROM orders',
'payments':'SELECT * FROM payment_transactions',
'recharges':'SELECT * FROM deposits',
'reconciliation':'SELECT * FROM settlements',
'referral_flags':'SELECT * FROM referral_reviews',
'ledger':'SELECT * FROM wallet_ledger',
'commissions':'SELECT * FROM commissions',
'withdrawals':'SELECT * FROM withdrawals',
'refunds':'SELECT * FROM refunds',
'adjustments':'SELECT * FROM adjustments',
'verification':'SELECT id,uid,kind,label,status,review,created FROM verification_requests',
'tickets':'SELECT * FROM support_tickets',
'referrals':'SELECT * FROM referrals',
'coupons':'SELECT * FROM coupons',
'banners':'SELECT * FROM banners',
'announcements':'SELECT message,created FROM notifications WHERE uid IS NULL',
'administrators':"SELECT id,name,email,role,created FROM users WHERE role<>'member'",
'audit':'SELECT * FROM audit_logs',
'sales':"""SELECT substr(created,1,10) AS day,count(*) orders,sum(amount) revenue FROM orders WHERE status IN ('Payment confirmed','Processing','Shipped','Delivered') GROUP BY substr(created,1,10) ORDER BY day DESC"""}
def edit_product():
    pid=field('id',40,True)
    data=dict(name=field('name'),category=field('category'),price=number('price',1,100000000,100),mrp=number('mrp',1,100000000,100),stock=number('stock'),description=field('description',2500),spec=field('spec',500),delivery=field('delivery'),rate=number('rate',0,10000,100),published=int('published' in request.form))
    require(data['rate']+sum(int(g.cfg.get(k,0)) for k in ('cashback','promotion','bonus'))<=10000,'Combined rates too high.')
    require(data['price']<=data['mrp'] and one('SELECT name FROM product_categories WHERE name=?',data['category']),'Check category or price.')
    if pid:
        require(run('UPDATE products SET '+','.join(k+'=?' for k in data)+' WHERE id=?',*data.values(),pid).rowcount,'Unknown product.')
    else:
        pid=new('P')
        insert('products',id=pid,**data,created=now())
    if pid:run("UPDATE hosted_catalog SET active=0 WHERE product=? AND price<>?",pid,data['price'])
    files=[f for f in request.files.getlist('images') if f]
    if files:
        run('DELETE FROM product_images WHERE product=?',pid)
        for i,f in enumerate(files[:6]):insert('product_images',id=str(i)+new(),product=pid,url=upload(f))
    require(val('SELECT count(*) FROM product_images WHERE product=?',pid),'Upload a product image.')
def act(tab):
    rid=field('id',80,True)
    action=field('action',50,True)
    if tab=='recovery':
        import time
        item=one('SELECT * FROM recovery_requests WHERE id=?'+lock(),rid)
        require(g.user['role']=='owner' and item and item['uid']!=uid() and item['status']=='Pending'
            and item['expires']>time.time() and action in ('Approved','Rejected'),'Request unavailable.')
        ref=field('reference',100,True)
        if action=='Approved':
            require(request.form.get('verified') and len(ref)>=8,'Independently verify identity and record a non-sensitive review reference.')
            require(one("SELECT id FROM users WHERE id=? AND version=? AND role='member' AND status='active'",item['uid'],item['version']),'Account changed.')
        run('UPDATE recovery_requests SET status=?,reviewer=?,review_ref=?,reviewed=?,expires=? WHERE id=?',
            action,uid(),ref,now(),min(item['expires'],int(time.time())+900),rid)
        notify(item['uid'],'Recovery request '+rid+' '+action.lower()+'.')
    elif tab=='products':
        if action=='archive':run('UPDATE products SET published=0 WHERE id=?',rid)
        else:edit_product()
    elif tab=='categories':run('INSERT INTO product_categories VALUES(?) ON CONFLICT DO NOTHING',field('name',60))
    elif tab=='coupons':run('INSERT INTO coupons VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET discount=excluded.discount,expires=excluded.expires',field('code',32).upper(),number('discount',1,90),field('expires',10))
    elif tab=='banners':
        if action=='remove':run('DELETE FROM banners WHERE id=?',rid)
        else:insert('banners',id=new(),title=field('title',45),body=field('body',130),image=upload(request.files['image']),created=now())
    elif tab=='announcements':notify(None,field('message',400))
    elif tab=='users':
        require(action in ('active','suspended') and run("UPDATE users SET status=?,version=version+1 WHERE role='member' AND id=?",action,rid).rowcount,'Only member status can change.')
    elif tab=='administrators':
        require(action in ('member','support','finance','manager') and run("UPDATE users SET role=?,version=version+1 WHERE id=? AND role<>'owner' AND NOT EXISTS (SELECT 1 FROM sandbox_authenticators WHERE uid=users.id) AND substr(email,-8)<>'.invalid'",action,rid).rowcount,'Select an existing verified member.')
        notify(rid,'Your account role changed to '+action)
    elif tab=='verification':
        v=one("SELECT * FROM verification_requests WHERE id=? AND status='Pending'"+lock(),rid)
        require(v and v['uid']!=uid() and action in ('Verified','Rejected'),'Review unavailable.')
        if rid.startswith('REAL'):
            require(g.user['role']=='owner' and (action=='Rejected' or field('external')=='yes'),'Owner must verify the actual identity or destination externally.')
        reason=field('reference')
        run('UPDATE verification_requests SET status=?,review=? WHERE id=?',action,reason,rid)
        notify(v['uid'],v['label']+' · '+action)
    elif tab=='withdrawals' and action=='reconcile':
        from services import payouts
        w=one('SELECT * FROM withdrawals WHERE id=?'+lock(),rid)
        require(w and w['uid']!=uid(),'Independent review required.')
        payouts.reconcile(rid,w['reference'] or field('payout_id'))
    elif tab=='withdrawals':
        if action=='Approved':require(not manual.available(),'Use the owner manual review screen.')
        w=one('SELECT * FROM withdrawals WHERE id=?'+lock(),rid)
        require(w and uid()!=w['uid'] and action in {'Pending':['Under review','Rejected'],'Under review':['Approved','Rejected'],'Approved':['Rejected']}.get(w['status'],[]),'Invalid review.')
        if action=='Approved':
            from services import payouts
            require(w['reviewer']!=uid() and summary(w['uid'])['balance']>=0,'Independent approval required.')
            if payouts.automatic():payouts.queue(w,field('fund',64))
        if w['status']=='Approved':require(not one('SELECT id FROM payout_jobs WHERE id=?',rid) and not app.config['LIVE'],'Reconcile approved transfers with the provider.')
        if action=='Rejected':
            reason=field('reason',250)
            insert('withdrawal_decisions',id=rid,reason=reason,reviewer=uid(),created=now())
            notify(w['uid'],'Withdrawal rejected. '+reason)
        if action=='Rejected':post(w['uid'],w['amount'],'Release','release-'+rid)
        run('UPDATE withdrawals SET status=?,reviewer=? WHERE id=?',action,uid(),rid)
        notify(w['uid'],rid+' · '+action)
    elif tab=='commissions':
        c=one('SELECT * FROM commissions WHERE id=?',rid)
        require(c and action=='Approve' and c['uid']!=uid(),'Cannot approve.')
        require(val('SELECT status FROM orders WHERE id=?'+lock(),c['order_id'])=='Delivered','Delivery required.')
        if one('SELECT * FROM referral_reviews WHERE order_id=?',c['order_id']):
            require(request.form.get('checked'),'Check the referral flag before approval.')
            run('UPDATE referral_reviews SET reviewer=? WHERE order_id=?',uid(),c['order_id'])
        require(run("UPDATE commissions SET status='Approved' WHERE id=? AND status='Pending'",rid).rowcount,'Already reviewed.')
        post(c['uid'],c['amount'],'Reward',rid)
    elif tab=='adjustments':
        require(not app.config['LIVE'],'Manual wallet adjustments disabled in live mode.')
        if action=='request':
            n=number('amount',-10000000,10000000,100)
            require(n and uid()!=rid and one('SELECT id FROM users WHERE id=?',rid),'Select a different member and a nonzero amount.')
            insert('adjustments',id=new('A'),uid=rid,author=uid(),reason=field('reason',300),amount=n,status='Pending',created=now())
        else:
            a=one("SELECT * FROM adjustments WHERE id=? AND status='Pending'"+lock(),rid)
            require(a and action in ('Approved','Rejected') and uid() not in (a['author'],a['uid']),'Independent reviewer required.')
            if action=='Approved':post(a['uid'],a['amount'],'Adjustment',rid)
            run('UPDATE adjustments SET status=? WHERE id=?',action,rid)
    elif tab=='orders':
        require(g.user['role']=='owner','Owner required.')
        o=one('SELECT * FROM orders WHERE id=?'+lock(),rid)
        require(o,'Unknown order.')
        if action=='Cancelled' and o['method']=='Reserve' and o['status']=='Pending':restore(rid,action)
        elif action=='Refunded' and o['method']=='Wallet' and o['status'] not in ('Cancelled','Refunded'):
            post(o['uid'],o['amount'],'Wallet refund','refund-'+rid)
            restore(rid,action)
        else:
            require({'Payment confirmed':'Processing','Processing':'Shipped','Shipped':'Delivered'}.get(o['status'])==action and action,'Invalid transition.')
            run('UPDATE orders SET status=?,tracking=? WHERE id=?',action,field('tracking',100,True) or o['tracking'],rid)
            notify(o['uid'],rid+' · '+action)
    elif tab=='payments':
        if action=='reconcile':reconcile(rid)
        elif action=='refund':
            t=one("SELECT * FROM payment_transactions WHERE id=? AND status='Successful'"+lock(),rid)
            require(g.user['role']=='owner' and t and t['order_id'] and not one('SELECT id FROM refunds WHERE tx=?',rid),'Only an owner can refund a captured order once.')
            require(t['amount']<1000000,'High value refunds require external dual approval and reconciliation.')
            r=payments.api('payments/'+t['payment']+'/refund',{'amount':t['amount'],'receipt':rid})
            insert('refunds',id=r['id'],tx=rid,status=r['status'],created=now())
            if r['status']=='processed':sync(rid,t['payment'])
        else:abort(400)
    elif tab=='settings':
        if app.config['LIVE'] and (request.form.get('registration')=='on' or request.form.get('gateway')=='on'):
            require(all(request.form.get(k,'').strip() and request.form[k].strip()!=v for k,v in policies.items()) and field('email') and field('phone'),'Replace all draft policies and provide support contacts first.')
        for k in [*policies,'brand','email','phone','whatsapp','registration','maintenance','gateway','referrals','colour']:
            v=field(k,3000,True)
            if k in ('phone','whatsapp') and v:require(v.isdigit(),'Use digits only.')
            if k=='colour':require(re.fullmatch('#[0-9a-fA-F]{6}',v),'Invalid colour.')
            save_setting(k,v)
        rates={k:number(k,0,10000,100) for k in ('cashback','promotion','bonus')}
        require(sum(rates.values())+val('SELECT max(rate) FROM products')<=10000,'Combined rewards exceed sale price.')
        for k,n in rates.items():save_setting(k,str(n))
        save_setting('threshold',str(number('threshold',1,1000000)))
        lo,hi,fee=number('minimum',1),number('maximum',1),number('fee')
        require(fee<lo<=hi,'Invalid limits.')
        for k,n in [('minimum',lo),('maximum',hi),('fee',fee)]:save_setting(k,str(n))
        if request.files.get('logo'):save_setting('logo',upload(request.files['logo']))
    else:abort(405)
    audit(tab+' '+rid+' '+action)
def stats():
    out={}
    for title,query in {'Members':'count(*) FROM users','Active':"count(*) FROM users WHERE status='active'",'Suspended':"count(*) FROM users WHERE status='suspended'",'Joined today':"count(*) FROM users WHERE substr(created,1,10)=?",'Products':'count(*) FROM products','Orders':'count(*) FROM orders','Sales':"sum(amount) FROM orders WHERE status IN ('Payment confirmed','Processing','Shipped','Delivered')",'Deposits':"sum(amount) FROM deposits WHERE status='Successful'",'Pending deposits':"sum(amount) FROM deposits WHERE status='Pending'",'Withdrawals':"sum(amount) FROM withdrawals WHERE status='Completed'",'Open withdrawals':"sum(amount) FROM withdrawals WHERE status IN ('Pending','Under review','Approved','Processing')",'Wallet balances':'sum(balance) FROM wallets WHERE balance>0','Approved rewards':"sum(amount) FROM commissions WHERE status='Approved'",'Refunds':"sum(amount) FROM orders WHERE status='Refunded'"}.items():
        v=val('SELECT '+query,*([now()[:10]] if '?' in query else []))
        out[title]=money(v) if query.startswith('sum') else v
    for label,date in [('Daily sales',now()[:10]),('Monthly sales',now()[:7])]:
        out[label]=money(val("SELECT sum(amount) FROM orders WHERE status IN ('Payment confirmed','Processing','Shipped','Delivered') AND created>=?",date))
    out['Large open requests']=val("SELECT count(*) FROM withdrawals WHERE amount>=1000000 AND status IN ('Pending','Under review','Approved')")
    out['Verified payments']=val("SELECT count(*) FROM payment_transactions WHERE status='Successful'")
    out['Net settlements']=money(val("SELECT sum(net) FROM settlements WHERE status='Processed'"))
    if app.config['SHOW_PLANS'] and not app.config['LIVE']:
        from services.simulation import sweep
        sweep()
        out['Active simulations']=val("SELECT count(*) FROM activations WHERE status='Active'")
        out['Pending plans']=val("SELECT count(*) FROM activations WHERE status='Pending'")
    out['Negative wallets']=val('SELECT count(*) FROM wallets WHERE balance<0')
    return out
@admin.route('/admin/withdrawals/<wid>',methods=['GET','POST'])
@allowed('owner')
def manual_request(wid):
    return manual.review(wid)

@admin.route('/admin',defaults={'tab':'overview'})
@admin.route('/admin/<tab>',methods=['GET','POST'])
@allowed('owner','finance','manager','support')
def panel(tab):
    role=g.user['role']
    tabs=['overview']+(owner+sum(access.values(),[]) if role=='owner' else access[role])
    if app.config['LIVE'] and 'adjustments' in tabs:tabs.remove('adjustments')
    if g.cfg.get('admin_email_sha256') and 'administrators' in tabs:tabs.remove('administrators')
    if tab not in tabs:abort(403)
    if request.method=='POST':
        act(tab)
        return go('/admin/'+tab,'Saved and recorded in the audit log.')
    data=dict(tab=tab,tabs=tabs,policies=policies,manual_mode=manual.available())
    if tab=='overview' and role in ('finance','owner'):
        data.update(stats=stats(),daily=rows(queries['sales']+' LIMIT 30')[::-1],activity=rows('SELECT * FROM audit_logs ORDER BY created DESC LIMIT 10'),growth=rows('SELECT substr(created,1,10) AS day,count(*) AS members FROM users GROUP BY substr(created,1,10) ORDER BY day DESC LIMIT 30')[::-1])
    if tab=='products':
        from services.hosted import GUIDE,TITLE,SAMPLES,RATES
        data['physical']=rows('SELECT p.id,p.name,p.price,p.stock,h.active FROM products p LEFT JOIN hosted_catalog h ON p.id=h.product WHERE p.id IN (?,?,?,?) ORDER BY p.id',*sorted(SAMPLES))
        data['rates']=RATES
        listing=one('SELECT * FROM hosted_catalog WHERE product=?',GUIDE)
        listing['page']=listing.get('page') or os.getenv('GUIDE_PAGE_ID','')
        data['listings']=[dict(id=GUIDE,name=TITLE,price=listing['price'],mapping=listing)]
        for item in rows('SELECT id,name,price FROM products ORDER BY created DESC'):
            if item['id'] not in SAMPLES and item['id']!=GUIDE:
                item['mapping']=one('SELECT * FROM hosted_catalog WHERE product=?',item['id'])
                data['listings'].append(item)
        data.update(cats=rows('SELECT * FROM product_categories'),p=one('SELECT * FROM products WHERE id=?',request.args.get('edit','')))
    if tab in queries:
        records=rows(queries[tab]+(' ORDER BY created DESC' if tab not in ('categories','coupons','sales') else ''))
        for r in records:
            if tab=='recovery':
                import time
                if r.pop('expires')<=time.time() and r['status'] in ('Pending','Approved'):r['status']='Expired'
            if tab=='withdrawals':
                r['net']=r['amount']-r['fee']
                if one('SELECT id FROM manual_withdrawals WHERE id=?',r['id']):
                    r['status']={'Processing':'Approved','Completed':'Paid'}.get(r['status'],r['status'])
                r['reason']=val('SELECT reason FROM withdrawal_decisions WHERE id=?',r['id']) or ''
            if tab=='commissions':r['flag']=val('SELECT reason FROM referral_reviews WHERE order_id=?',r['order_id']) or ''
            if tab=='verification':
                detail=unseal(val('SELECT payload FROM verification_requests WHERE id=?',r['id']))
                if role=='owner' and r['id'].startswith('REAL') and r['status']=='Pending' and not request.args.get('export') and request.args.get('inspect')==r['id']:
                    r['review_details']=str(detail)
                    audit('Viewed real verification '+r['id'])
                r['applicant']=detail['name']
                r['provider_reference']=detail.get('reference','')
            if 'address' in r:r['address']=unseal(r['address']) if role=='owner' else 'Restricted'
        q=request.args.get('q','').lower()
        records=[r for r in records if q in ' '.join(map(str,r.values())).lower() and request.args.get('start','')<=r.get('created',r.get('day',''))[:10]<=(request.args.get('end') or '9999')]
        if request.args.get('export') and records:
            audit('Export '+tab)
            cols=list(records[0])
            if request.args['export']=='pdf':return pdf(tab,[' | '.join(k+' '+str(v) for k,v in r.items()) for r in records])
            f=io.StringIO()
            writer=csv.writer(f)
            writer.writerow(cols)
            for r in records:writer.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@')) else v for v in r.values()])
            return Response(f.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename='+tab+'.csv'})
        data.update(records=records)
    return render_template('admin.html',**data)
