import hmac,time
from flask import Blueprint
from models import *
from routes.auth import account,signed,password,check_password_hash

mobile_auth=Blueprint('mobile_auth',__name__)

def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()

def new_key():
    return secrets.token_urlsafe(24)

def show_once(mid,key):
    session['new_key']=seal([mid,key,int(time.time())+300])

def lookup(identity):
    if identity.startswith('+91'):identity=identity[3:].strip()
    return one("""SELECT u.id,u.version,m.recovery_digest FROM mobile_accounts m JOIN users u ON m.uid=u.id
        WHERE u.status='active' AND u.role='member' AND (lower(m.username)=? OR u.mobile=? OR u.id=?)"""+lock(),
        identity.lower(),identity,identity.upper())

def sponsor_id(code):
    if not code:return None
    require(g.cfg.get('referrals')!='off','Referrals are currently closed.')
    sponsor=val("SELECT id FROM users WHERE code=? AND status='active'",code)
    require(sponsor,'Referral code is invalid or inactive.')
    return sponsor

@mobile_auth.post('/register/referral')
def check_referral():
    try:
        sponsor_id(field('ref',30).upper())
        return {'valid':True}
    except Problem:return {'valid':False}

@mobile_auth.route('/register',methods=['GET','POST'])
def register():
    require(g.cfg.get('registration')!='off','Registration is closed.')
    if request.method=='GET':return render_template('mobile.html',mode='register')
    try:
        name=field('username',30)
        require(re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{2,29}',name) and not re.fullmatch('[gG][a-fA-F0-9]{12}',name),
            'Use 3–30 letters, numbers or underscores, starting with a letter. Member IDs are reserved.')
        phone=field('mobile',16)
        if phone.startswith('+91'):phone=phone[3:].strip()
        require(re.fullmatch('[6-9][0-9]{9}',phone),'Enter a valid 10-digit Indian mobile number.')
        require(request.form.get('terms'),'Accept the terms and conditions to continue.')
        sponsor=sponsor_id(field('ref',30,True).upper())
        if pg():
            for value in [name.lower(),phone]:run('SELECT pg_advisory_xact_lock(?)',int(fingerprint(value)[:15],16))
        require(not one('SELECT id FROM users WHERE mobile=?',phone),'Mobile number already registered.')
        require(not one('SELECT uid FROM mobile_accounts WHERE lower(username)=?',name.lower()) and
            not one('SELECT id FROM users WHERE lower(name)=? OR id=?',name.lower(),name.upper()),'Username already in use.')
        pw=password(8)
        mid=account(name,new().lower()+'@mobile.invalid',phone,pw,sponsor)
        key=new_key()
        insert('mobile_accounts',uid=mid,mobile=phone,username=name,recovery_digest=fingerprint(key))
        run('UPDATE users SET notify=0 WHERE id=?',mid)
        result=signed(one('SELECT * FROM users WHERE id=?',mid),False)
        show_once(mid,key)
        flash('Welcome to Growth. Your member ID is '+mid)
        return result
    except Problem as exc:
        return render_template('mobile.html',mode='register',error=str(exc)),400

@mobile_auth.route('/forgot',methods=['GET','POST'])
def recovery():
    if request.method=='GET':return render_template('mobile.html',mode='forgot')
    target=lookup(field('identity'))
    rid=new('R')
    secret=new_key()
    if target and val('SELECT count(*) FROM recovery_requests WHERE uid=? AND created>?',target['id'],now(3600))<5:
        insert('recovery_requests',id=rid,uid=target['id'],version=target['version'],secret_digest=fingerprint(secret),
            created=now(),expires=int(time.time())+86400,status='Pending')
        notify(target['id'],'Password assistance requested. If this was not you, contact support. '+rid)
        audit('Recovery requested '+rid)
    session['recovery']=[rid,secret]
    return redirect('/forgot/request')

def reset_password(target):
    pw=password(8)
    mid=target['id']
    require(run("UPDATE users SET password=?,version=version+1 WHERE id=? AND version=? AND role='member' AND status='active'",
        pw,mid,target['version']).rowcount,'Account changed. Start again.')
    key=new_key()
    run('UPDATE mobile_accounts SET recovery_digest=? WHERE uid=?',fingerprint(key),mid)
    run("UPDATE recovery_requests SET status='Closed' WHERE uid=? AND status IN ('Approved','Pending')",mid)
    notify(mid,'Password reset. All old sessions and recovery keys have been revoked.')
    audit('Password reset for '+mid)
    session.clear()
    response=signed(one('SELECT * FROM users WHERE id=?',mid),False)
    show_once(mid,key)
    return response

@mobile_auth.route('/forgot/key',methods=['GET','POST'])
def key_reset():
    if request.method=='GET':return render_template('mobile.html',mode='key')
    target=lookup(field('identity'))
    require(target and hmac.compare_digest(target['recovery_digest'],fingerprint(field('key'))),'Invalid account or recovery key.')
    return reset_password(target)

@mobile_auth.route('/forgot/request',methods=['GET','POST'])
def recovery_status():
    rid,secret=session.get('recovery',('',''))
    require(rid,'Request assistance from the password recovery page first.')
    record=one('SELECT * FROM recovery_requests WHERE id=?',rid)
    approved=bool(record and record['status']=='Approved' and record['expires']>time.time()
        and hmac.compare_digest(record['secret_digest'],fingerprint(secret)))
    if request.method=='GET':
        return render_template('mobile.html',mode='request',rid=rid,approved=approved,
            closed=bool(record and (record['status'] in ('Rejected','Closed') or record['expires']<=time.time())))
    require(approved,'Identity verification and approval in this browser are required.')
    target=lookup(record['uid'])
    require(target and target['version']==record['version'],'Request expired.')
    return reset_password(target)

@mobile_auth.route('/security-check',methods=['GET','POST'])
@allowed('member')
def security_check():
    c=one("SELECT * FROM challenges WHERE id=? AND purpose='financial'"+lock(),session.get('cid',''))
    require(c and c['expires']>time.time() and c['attempts']<5,'Confirmation expired. Start again.')
    action,data=unseal(c['payload'])
    require(uid()==data[0] and g.user['version']==data[1],'Account changed. Sign in again.')
    if request.method=='GET':return render_template('mobile.html',mode='financial',action=action)
    require(action in ('verification','withdrawal'),'Invalid confirmation.')
    valid=check_password_hash(g.user['password'],request.form.get('password','')[:129])
    if action=='withdrawal':
        digest=val('SELECT recovery_digest FROM mobile_accounts WHERE uid=?',uid())
        valid=valid and digest and hmac.compare_digest(digest,fingerprint(request.form.get('key','').strip()[:160]))
    if not valid:
        run('UPDATE challenges SET attempts=attempts+1 WHERE id=?',c['id'])
        return go('/security-check','Check your password.' if action=='verification' else 'Check your password and private recovery key.')
    run('DELETE FROM challenges WHERE id=?',c['id'])
    session.pop('cid',None)
    from routes.member import confirm
    return confirm(action,data[2])
