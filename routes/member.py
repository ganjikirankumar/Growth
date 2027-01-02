import time
from flask import Blueprint,Response,jsonify,send_file
from models import *
from routes.auth import challenge,password,check_password_hash
from services.payments import start
from services import cash

member=Blueprint('member',__name__)
def totals(user):
    from services.simulation import sweep,balances
    if not app.config['LIVE'] and request.path in ('/dashboard','/wallet','/api/v1/me'):sweep(user)
    w=summary(user)
    if app.config['SHOW_PLANS'] and not app.config['LIVE']:w.update(balances(user))
    w['purchases']=val("SELECT sum(amount) FROM orders WHERE uid=? AND status IN ('Payment confirmed','Processing','Shipped','Delivered')",user)
    w['outstanding']=val("SELECT sum(amount) FROM payment_transactions WHERE uid=? AND status='Pending'",user)
    w.update(one("""SELECT count(*) team,count(CASE WHEN status='active' THEN 1 END) active FROM users WHERE sponsor=?""",user))
    w['orders']=val('SELECT count(*) FROM orders WHERE uid=?',user)
    w['deposits']=val("SELECT sum(amount) FROM deposits WHERE uid=? AND status='Successful'",user)
    w['withdrawn']=val("SELECT sum(amount) FROM withdrawals WHERE uid=? AND status='Completed'",user)
    w['pending']=val("SELECT sum(amount) FROM withdrawals WHERE uid=? AND status IN ('Pending','Under review','Approved','Processing')",user)
    for key,date in [('today',now()[:10]),('week',now(604800)),('month',now()[:7]),('lifetime','')]:
        w[key]=val("SELECT sum(amount) FROM commissions WHERE uid=? AND status='Approved' AND created>=?",user,date)
    for k,kind in [('direct','Direct sale'),('referral','Referral sale')]:
        w[k]=val("SELECT sum(amount) FROM commissions WHERE uid=? AND kind=? AND status='Approved'",user,kind)
    w['inactive']=w['team']-w['active']
    w['sales']=val("SELECT sum(o.amount-o.delivery) FROM orders o JOIN users u ON o.uid=u.id WHERE u.sponsor=? AND o.status='Delivered'",user)
    w['unapproved']=val("SELECT sum(amount) FROM commissions WHERE uid=? AND status='Pending'",user)
    return {k:int(v) for k,v in w.items()}
def invite():
    return (app.config['PUBLIC_URL'] or request.url_root.rstrip('/'))+'/register?ref='+g.user['code']
@member.get('/api/v1/me')
@allowed()
def me():return jsonify(id=uid(),paise=totals(uid()))
@member.get('/invite.svg')
@allowed()
def qr():
    from reportlab.graphics.barcode import createBarcodeDrawing
    svg=createBarcodeDrawing('QR',value=invite(),width=220,height=220).asString('svg')
    return Response(svg,mimetype='image/svg+xml')
@member.route('/admin/cash',methods=['GET','POST'])
@allowed('owner')
def cash_review():
    return cash.manage()

@member.route('/<section>',methods=['GET','POST'])
@allowed()
def page(section):
    if section=='withdraw' and cash.active():return cash.customer()
    if section not in ('dashboard','team','profile','wallet','earnings','verify-account','support','notifications','invite','settings','withdraw','deposit','history'):abort(404)
    if request.method=='POST':
        if section=='profile':
            avatar=request.files.get('avatar')
            run('UPDATE users SET name=?,avatar=?,address=?,notify=? WHERE id=?',field('name',80),upload(avatar) if avatar else g.user['avatar'],seal(field('address',500,True)),int('notify' in request.form),uid())
        elif section=='settings':
            require(check_password_hash(g.user['password'],request.form.get('old','')[:129]),'Current password incorrect.')
            run('UPDATE users SET password=?,version=version+1 WHERE id=?',password(8 if g.user['email'].endswith('@mobile.invalid') else 12),uid())
            session.clear()
            return go('/login','Password changed. Sign in again.')
        elif section=='deposit':
            require(wallet_enabled(),'Live wallet top-ups are unavailable.')
            return start(number('amount',10000,5000000,100))
        elif section=='verify-account':
            kind=field('kind')
            require(kind in ('Identity','Bank','UPI'),'Unknown type.')
            data={'name':field('name',80)}
            if kind=='Identity':
                data.update(dob=field('dob'),address=field('address',500),reference=field('reference'))
                label='Identity review'
            elif kind=='Bank':
                a=field('account')
                require(re.fullmatch(r'\d{8,20}',a) and a==field('confirm') and re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}',field('ifsc')),'Check bank information.')
                data.update(account=a,bank=field('bank'),branch=field('branch'),ifsc=field('ifsc'))
                label='Bank •••• '+a[-4:]
            else:
                upi=field('upi')
                require(re.fullmatch(r'[\w.-]{2,}@[a-zA-Z]{2,}',upi),'Invalid UPI ID.')
                data.update(upi=upi)
                label='UPI '+upi[:2]+'••••'
            if cash.active():
                require(g.user['role']=='member' and not g.user['email'].endswith('@sandbox.invalid'),'Verified member access required.')
                data['purpose']='real'
            return challenge(g.user['email'],'verification',[uid(),g.user['version'],[kind,label,data]])
        elif section=='withdraw':
            from services.payouts import enabled
            from services.manual import available
            require(not app.config['LIVE'] or enabled() or available(),'Payout service is not configured.')
            n=number('amount',int(g.cfg.get('minimum',100))*100,int(g.cfg.get('maximum',25000))*100,100)
            require(n<=summary(uid())['eligible'] and n>int(g.cfg.get('fee',0))*100,'Not enough eligible earnings.')
            return challenge(g.user['email'],'withdrawal',[uid(),g.user['version'],[n,field('destination'),int(g.cfg.get('fee',0))*100]])
        elif section=='support':
            tid=new('S')
            insert('support_tickets',id=tid,uid=uid(),subject=field('subject'),status='Open',created=now())
            reply(tid)
            return redirect('/ticket/'+tid)
        else:abort(405)
        return go('/'+section,'Changes saved.')
    data=dict(section=section,w=totals(uid()),link=invite(),address=unseal(g.user['address']) if g.user['address'] else '')
    if cash.active() and section in ('dashboard','wallet','earnings'):data['cash_balance']=cash.balance(uid())
    if section=='profile':data['mobile_account']=one('SELECT * FROM mobile_accounts WHERE uid=? AND mobile=?',uid(),g.user['mobile'])
    if section in ('dashboard','wallet','history'):
        data['ledger']=rows('SELECT * FROM wallet_ledger WHERE uid=? ORDER BY created DESC'+(' LIMIT 5' if section=='dashboard' else ''),uid())
    if section=='dashboard':
        from services.guide import entitled
        data['has_guide']=entitled(uid())
        if session.get('new_key'):
            mid,key,expiry=unseal(session.pop('new_key'))
            if mid==uid() and expiry>time.time():data['private_key']=key
        data['plans_list']=[] if not app.config['SHOW_PLANS'] or app.config['LIVE'] else rows("SELECT id,name,image,amount,days FROM plans WHERE status='Published' ORDER BY position,name")
        data['guide_price']=val("SELECT price FROM hosted_catalog WHERE product='GDG01'")
        data['latest']=rows('SELECT ref,title,state,amount FROM hosted_sales WHERE uid=? ORDER BY created DESC LIMIT 3',uid())
        data.update(items=[i for i in products() if i['id']!='GDG01'],banners=rows('SELECT * FROM banners ORDER BY created DESC LIMIT 5'))
    if section in ('dashboard','notifications'):
        data['notes']=rows('SELECT * FROM notifications WHERE uid=? OR uid IS NULL ORDER BY created DESC'+(' LIMIT 3' if section=='dashboard' else ''),uid())
    if section in ('profile','verify-account','withdraw'):
        data['checks']=rows('SELECT id,label,status,kind,review FROM verification_requests WHERE uid=? ORDER BY created DESC',uid())
    queries={'settings':"SELECT event,created FROM login_history WHERE uid=? ORDER BY created DESC LIMIT 30",'deposit':'SELECT d.*,(SELECT id FROM wallet_ledger WHERE ref=d.id AND uid=d.uid) receipt FROM deposits d WHERE uid=? ORDER BY created DESC','withdraw':'SELECT w.*,d.reason,EXISTS(SELECT 1 FROM manual_withdrawals m WHERE m.id=w.id) is_manual FROM withdrawals w LEFT JOIN withdrawal_decisions d ON d.id=w.id WHERE uid=? ORDER BY w.created DESC','support':'SELECT * FROM support_tickets WHERE uid=? ORDER BY created DESC','earnings':'SELECT * FROM commissions WHERE uid=? ORDER BY created DESC','team':"""SELECT u.id,u.status,u.created,coalesce(sum(CASE WHEN c.status<>'Reversed' THEN c.amount ELSE 0 END),0) rewards FROM users u LEFT JOIN orders o ON o.uid=u.id LEFT JOIN commissions c ON c.order_id=o.id AND c.uid=u.sponsor WHERE u.sponsor=? GROUP BY u.id,u.status,u.created ORDER BY u.created DESC"""}
    if section in queries:data['records']=rows(queries[section],uid())
    from services.manual import available
    data['manual_mode']=available()
    if section in ('dashboard','wallet'):
        data['real_totals']=one("SELECT count(*) n,coalesce(sum(amount-refunded),0) spent FROM hosted_sales WHERE uid=? AND state='paid'",uid())
    if section=='dashboard':
        data['downloads']=rows("SELECT title,ref FROM hosted_sales WHERE uid=? AND state='paid' AND asset IS NOT NULL ORDER BY updated DESC",uid())
    return render_template('member.html',**data)
def confirm(k,data):
    if k=='verification':
        kind,label,details=data
        live=cash.active() and details.pop('purpose',None)=='real'
        insert('verification_requests',id=new('REAL' if live else 'V'),uid=uid(),kind=kind,label=label,payload=seal(details),status='Pending',created=now())
        notify(uid(),label+' submitted for review.')
        return go('/verify-account','Verification requested.')
    require(k=='withdrawal','Unknown request.')
    n,dest,fee=data
    if fee=='real':return cash.submit(n,dest)
    require(not cash.active(),'Please start a new request.')
    require(val("SELECT count(*) FROM verification_requests WHERE kind='Identity' AND uid=? AND status='Verified'",uid()),'Identity review required.')
    require(one("SELECT id FROM verification_requests WHERE uid=? AND id=? AND kind<>'Identity' AND status='Verified'",uid(),dest),'Select a verified destination.')
    one('SELECT id FROM users WHERE id=?'+lock(),uid())
    require(summary(uid())['eligible']>=n and not val("SELECT count(*) FROM withdrawals WHERE uid=? AND status IN ('Pending','Under review','Approved','Processing')",uid()),'Insufficient eligible earnings or another request is open.')
    wid=new('W')
    post(uid(),-n,'Hold',wid)
    insert('withdrawals',id=wid,uid=uid(),amount=n,fee=fee,destination=dest,status='Pending',created=now())
    for owner in rows("SELECT id FROM users WHERE role='owner' AND status='active' AND id<>?",uid()):
        notify(owner['id'],'Withdrawal request '+wid+' from '+uid()+' for '+money(n)+'. Review in Admin > Withdrawals.')
    audit('Withdrawal requested '+wid)
    return go('/withdraw','Request sent to the admin. Earnings reserved for review.')
@member.post('/cancel/<wid>')
@allowed()
def cancel(wid):
    w=one("SELECT * FROM withdrawals WHERE uid=? AND id=? AND status='Pending'"+lock(),uid(),wid)
    require(w,'Request no longer pending.')
    post(uid(),w['amount'],'Release','release-'+wid)
    run("UPDATE withdrawals SET status='Cancelled' WHERE id=?",wid)
    return go('/withdraw','Hold released.')
def reply(tid):
    f=request.files.get('attachment')
    insert('support_messages',id=new(),ticket=tid,uid=uid(),message=field('message',2500),attachment=upload(f,True) if f else '',created=now())
@member.route('/ticket/<tid>',methods=['GET','POST'])
@allowed()
def ticket(tid):
    t=one('SELECT * FROM support_tickets WHERE id=?',tid)
    staff=g.user['role'] in ('support','owner')
    if not t or (not staff and t['uid']!=uid()):abort(404)
    if request.method=='POST':
        require(t['status']!='Closed','This ticket is closed.')
        reply(tid)
        if staff:
            status=field('status')
            require(status in ('In progress','Resolved','Closed'),'Invalid status.')
            run('UPDATE support_tickets SET status=? WHERE id=?',status,tid)
            notify(t['uid'],'Support replied · '+tid)
        else:run("UPDATE support_tickets SET status='Open' WHERE id=?",tid)
        return redirect('/ticket/'+tid)
    return render_template('ticket.html',t=t,staff=staff,messages=rows('SELECT * FROM support_messages WHERE ticket=? ORDER BY created',tid))
def pdf(title,lines,hosted=False):
    from reportlab.pdfgen.canvas import Canvas
    import textwrap
    out=io.BytesIO()
    c=Canvas(out,pagesize=(595,842))
    def header():
        c.setFillColorRGB(.04,.32,.22)
        c.setFont('Helvetica-Bold',18)
        c.drawString(36,793,'Growth   /   '+title)
        c.setFont('Helvetica',10)
        c.drawString(36,767,('INR   |   '+now()[:19]+' IST') if hosted or app.config['LIVE'] else 'SANDBOX   |   INR   |   '+now()[:19]+' IST   |   No cash value')
        return 732
    y=header()
    for line in lines:
        for s in textwrap.wrap(line,90):
            if y<45:c.showPage();y=header()
            c.drawString(36,y,s)
            y-=16
        y-=6
    c.save()
    out.seek(0)
    return send_file(out,as_attachment=True,download_name='Growth-'+title+'.pdf',mimetype='application/pdf')
@member.get('/receipt/<rid>')
@allowed()
def receipt(rid):
    t=one('SELECT * FROM wallet_ledger WHERE uid=? AND id=?',uid(),rid)
    if t:return pdf('Receipt',[rid,t['created'],t['kind'],t['ref'],'INR '+money(t['amount'])[1:]])
    o=one('SELECT * FROM orders WHERE uid=? AND id=?',uid(),rid)
    if not o:abort(404)
    return pdf('Order invoice',[rid,uid(),o['created'],o['status'],o['method']]+[i['name']+' x '+str(i['quantity'])+' @ INR '+money(i['price'])[1:] for i in rows('SELECT * FROM order_items WHERE order_id=?',rid)]+[k.title()+' INR '+money(o[k])[1:] for k in ('discount','delivery','amount')])
