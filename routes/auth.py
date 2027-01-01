import hmac,time,smtplib,ssl
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from cryptography.hazmat.primitives.hashes import SHA1
from email.message import EmailMessage
from flask import Blueprint
from werkzeug.security import generate_password_hash,check_password_hash
from models import *

auth=Blueprint('auth',__name__)
def history(event,user=None):
    insert('login_history',id=new(),uid=user,source=request.remote_addr,event=event,created=now())
def challenge(email,purpose,payload):
    if email.endswith('@sandbox.invalid') and purpose in ('withdrawal','verification') and not app.config['LIVE']:
        payload=dict(id=payload[0],version=payload[1],action=purpose,fields=payload[2])
        purpose='operation'
    require(val("SELECT count(*) FROM challenges WHERE email=? AND expires>?",email,int(time.time()))<5,"Too many codes. Try again in ten minutes.")
    run("DELETE FROM challenges WHERE expires<?",int(time.time()))
    code=f"{secrets.randbelow(1000000):06d}"
    cid=new()
    insert('challenges',id=cid,email=email,purpose=purpose,digest=hmac.digest(app.secret_key.encode(),(cid+code).encode(),'sha256').hex(),payload=seal(payload),expires=int(time.time())+600)
    if email and purpose not in ('enroll','recover','staffcode','operation'):
        require(not email.endswith('@sandbox.invalid'),'This action requires an email-verified account.')
        if app.testing:app.extensions['code']=code
        elif os.getenv('RESEND_API_KEY'):
            from services.mail import send_email
            try:send_email(email,'Growth verification',f'Your code for {purpose} is {code}. Expires in ten minutes. Never share this code.')
            except Exception:raise Problem('Verification email could not be sent. Check your email configuration.')
        elif os.getenv('SMTP_HOST'):
            msg=EmailMessage()
            msg['From']=os.environ['SMTP_FROM']
            msg['To']=email
            msg['Subject']='Growth verification'
            msg.set_content(f"Your code for {purpose} is {code}. Expires in ten minutes. Never share this code.")
            try:
                with smtplib.SMTP(os.environ['SMTP_HOST'],int(os.getenv('SMTP_PORT','587')),timeout=10) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD'])
                    smtp.send_message(msg)
            except Exception:raise Problem('Email unavailable. Check the SMTP configuration.')
        elif not app.config['PRODUCTION']: print('LOCAL ONLY |',purpose,'|',email,'|',code,flush=True)
        else:raise Problem('Verification email is not configured.')
    session['cid']=cid
    return redirect('/verify')
def password():
    p=request.form.get('password','')
    require(12<=len(p)<=128 and p==request.form.get('confirm'),'Passwords must match and contain 12–128 characters.')
    return generate_password_hash(p)
def signed(user,remember,otp=False):
    if user['role']!='member' and not (otp and admin_identity(user)):abort(403)
    session.clear()
    if otp:session['otp_uid']=user['id']
    session.permanent=remember
    session.update(uid=user['id'],v=user['version'],since=int(time.time()))
    history('Signed in',user['id'])
    return redirect('/dashboard' if user['role']=='member' else '/admin')
def account(name,email,mobile,pw,sponsor=None,role='member'):
    mid=new('G')[:13]
    insert('users',id=mid,name=name,email=email,mobile=mobile,password=pw,sponsor=sponsor,role=role,created=now(),consent=now(),code=new('GR')[:12])
    notify(mid,'Welcome to Growth. Your member ID is '+mid)
    if sponsor:notify(sponsor,'A new member joined via your invitation.')
    return mid
def sandbox_signup():
    return app.config['PRODUCTION'] and not app.config['LIVE'] and not (os.getenv('RESEND_API_KEY') or os.getenv('SMTP_HOST'))

def authenticator(key):
    return TOTP(base64.b32decode(key),6,SHA1(),30)

@auth.route('/owner-setup',methods=['GET','POST'])
def owner_setup():
    if app.config['LIVE'] or val("SELECT count(*) FROM users WHERE role='owner'"):abort(404)
    if request.method=='GET':return render_template('owner_setup.html')
    email=field('email').lower()
    require(admin_identity(dict(role='owner',email=email)),'Invitation expired or invalid.')
    digest=hashlib.sha256(field('invitation',100).encode()).hexdigest()
    grant=one("SELECT * FROM challenges WHERE id='first-owner' AND purpose='owner-invite' AND expires>?",int(time.time()))
    require(grant and hmac.compare_digest(grant['digest'],digest) and grant['email']==email,'Invitation expired or invalid.')
    require(not one('SELECT id FROM users WHERE email=?',email),'An existing account requires manual review.')
    require(len(request.form.get('password',''))>=14,'Use at least 14 characters.')
    return challenge(email,'enroll',dict(name=field('name',80),pw=password(),sponsor=None,grant=digest,
        key=base64.b32encode(secrets.token_bytes(20)).decode()))

def sandbox_verify(c):
    require(not app.config['LIVE'],'Test accounts are unavailable.')
    data=unseal(c['payload'])
    enroll=c['purpose']=='enroll'
    if enroll:
        if data.get('grant'):
            require(one("SELECT id FROM challenges WHERE id='first-owner' AND purpose='owner-invite' AND email=? AND digest=? AND expires>?"+lock(),c['email'],data['grant'],int(time.time())),'Invitation expired or already used.')
            require(not val("SELECT count(*) FROM users WHERE role='owner' OR email=?",c['email']),'Owner setup already completed.')
        else:require(sandbox_signup() and g.cfg.get('registration')!='off','Registration is closed.')
        key=data['key']
        if request.method=='GET':
            from reportlab.graphics.barcode import createBarcodeDrawing
            uri=authenticator(key).get_provisioning_uri(c['id'][:8],'Growth Sandbox')
            svg=createBarcodeDrawing('QR',value=uri,width=220,height=220).asString('svg')
            return render_template('auth.html',mode='verify',purpose='enroll',key=key,qr=base64.b64encode(svg.encode() if isinstance(svg,str) else svg).decode())
    else:
        if request.method=='GET':return render_template('auth.html',mode='verify',purpose=c['purpose'])
        row=one("SELECT a.* FROM sandbox_authenticators a JOIN users u ON u.id=a.uid WHERE a.uid=? AND u.version=? AND u.status='active'"+lock(),data['id'],data['version'])
        if row and c['purpose']=='recover' and val('SELECT role FROM users WHERE id=?',row['uid'])!='member':row=None
        key=unseal(row['secret']) if row else None
    code=field('otp',8).encode()
    step=int(time.time())//30
    match=next((s for s in (step,step-1,step+1) if key and hmac.compare_digest(authenticator(key).generate(s*30),code)),None)
    if match is None or (not enroll and match<=row['last_step']):
        run('UPDATE challenges SET attempts=attempts+1 WHERE id=?',c['id'])
        return go('/verify','Invalid or used code. Enter a fresh code from your authenticator.')
    run('DELETE FROM challenges WHERE id=?',c['id'])
    if enroll:
        role='member'
        if data.get('grant'):
            require(run("DELETE FROM challenges WHERE id='first-owner' AND digest=?",data['grant']).rowcount,'Invitation already used.')
            role='owner'
            audit('Sandbox owner invitation redeemed')
        mid=account(data['name'],c['email'],'test-'+c['id'],data['pw'],data['sponsor'],role)
        insert('sandbox_authenticators',uid=mid,secret=seal(key),last_step=match)
        run('UPDATE users SET notify=0 WHERE id=?',mid)
        response=signed(one('SELECT * FROM users WHERE id=?',mid),False,otp=True)
        flash('Owner access active. Keep your authenticator for future sign-ins.' if role=='owner' else 'Save your member ID '+mid+' for login and keep your authenticator for password recovery.')
        return response
    run('UPDATE sandbox_authenticators SET last_step=? WHERE uid=?',match,row['uid'])
    if c['purpose']=='operation':
        require(g.user and uid()==row['uid'],'Sign in again.')
        from routes.member import confirm
        return confirm(data['action'],data['fields'])
    if c['purpose']=='staffcode':
        return signed(one('SELECT * FROM users WHERE id=?',row['uid']),False,otp=True)
    run('UPDATE users SET password=?,version=version+1 WHERE id=?',password(),row['uid'])
    session.clear()
    return go('/login','Password updated. Sign in with your member ID.')

@auth.route('/register',methods=['GET','POST'])
def register():
    if app.config['PRODUCTION'] and not sandbox_signup() and not (os.getenv('RESEND_API_KEY') or os.getenv('SMTP_HOST')):
        return render_template('message.html',title='Registration opens soon',message='Email verification is being configured. You can browse the catalogue in the meantime.')
    if g.cfg.get('registration')=='off':raise Problem('Registration is closed.')
    if request.method=='POST':
        require(request.form.get('terms'),'Accept the terms to continue.')
        ref=field('ref',30,True).upper()
        sponsor=val("SELECT id FROM users WHERE code=? AND status='active'",ref)
        require(not ref or g.cfg.get('referrals')!='off','Referrals disabled.')
        require(not ref or sponsor,'Invalid sponsor code.')
        if sandbox_signup():
            return challenge(new().lower()+'@sandbox.invalid','enroll',dict(name=field('name',80),pw=password(),sponsor=sponsor or None,key=base64.b32encode(secrets.token_bytes(20)).decode()))
        email=field('email').lower()
        require(hashlib.sha256(email.encode()).hexdigest()!=g.cfg.get('admin_email_sha256'),'This email is reserved.')
        mobile=field('mobile')
        require(re.fullmatch(r'[^@\s,;<>]+@[\w.-]+\.[a-z]{2,}',email) and re.fullmatch(r'[6-9]\d{9}',mobile),'Enter a valid email and Indian mobile number.')
        require(not one('SELECT id FROM users WHERE mobile=? OR email=?',mobile,email),'Mobile number or email already registered.')
        return challenge(email,'register',[field('name',80),email,mobile,password(),sponsor or None])
    return render_template('auth.html',mode='register',sandbox=sandbox_signup())
@auth.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        key=field('identity')
        u=one('SELECT * FROM users WHERE id=? OR mobile=? OR email=?',key.upper(),key,key.lower())
        if u and u['role']!='member' and g.cfg.get('admin_email_sha256'):
            if not admin_identity(u) or key.lower()!=u['email']:u={}
        if not u or (u['email'].endswith('@sandbox.invalid') and (app.config['LIVE'] or key.upper()!=u['id'])) or u['status']!='active' or not check_password_hash(u['password'],field('password',128)):
            history('Failed login',u.get('id'))
            return go('/login','Invalid sign-in details or inactive account.')
        remember=bool(request.form.get('remember'))
        if u['role']!='member' and not app.config['LIVE'] and one('SELECT uid FROM sandbox_authenticators WHERE uid=?',u['id']):
            return challenge(u['id'],'staffcode',dict(id=u['id'],version=u['version']))
        if u['role']!='member':return challenge(u['email'],'admin',[u['id'],u['version']])
        return signed(u,remember)
    return render_template('auth.html',mode='login')
@auth.route('/forgot',methods=['GET','POST'])
def forgot():
    if request.method=='POST':
        identity=field('email').lower()
        if not app.config['LIVE'] and '@' not in identity:
            return challenge(identity,'recover',dict(id=identity.upper(),version=val('SELECT version FROM users WHERE id=?',identity.upper())))
        u=one("SELECT * FROM users WHERE email=? AND status='active'",identity)
        return challenge(u.get('email',''),'reset',[u.get('id'),u.get('version')])
    return render_template('auth.html',mode='forgot')
@auth.route('/verify',methods=['GET','POST'])
def verify():
    c=one('SELECT * FROM challenges WHERE id=?'+lock(),session.get('cid',''))
    require(c and c['expires']>time.time() and c['attempts']<5,'Code expired. Please start again.')
    k=c['purpose']
    if k in ('enroll','recover','staffcode','operation'):return sandbox_verify(c)
    if request.method=='GET':return render_template('auth.html',mode='verify',purpose=k,local=not app.config['PRODUCTION'] and not os.getenv('SMTP_HOST') and not os.getenv('RESEND_API_KEY'))
    digest=hmac.digest(app.secret_key.encode(),(c['id']+field('otp',8)).encode(),'sha256').hex()
    if not hmac.compare_digest(c['digest'],digest):
        run('UPDATE challenges SET attempts=attempts+1 WHERE id=?',c['id'])
        return go('/verify','Invalid code. Five attempts allowed.')
    data=unseal(c['payload'])
    run('DELETE FROM challenges WHERE id=?',c['id'])
    if k=='register':
        require(not one('SELECT id FROM users WHERE mobile=? OR email=?',data[2],data[1]),'Already registered.')
        mid=account(*data)
        session.clear()
        return go('/login','Registration confirmed. Your ID is '+mid)
    user=one("SELECT * FROM users WHERE id=? AND status='active'"+lock(),data[0])
    require(user and user['version']==data[1],'Please sign in again.')
    if k=='admin':return signed(user,False,otp=True)
    if k=='reset':
        run('UPDATE users SET password=?,version=version+1 WHERE id=?',password(),data[0])
        notify(data[0],'Password reset. Previous sessions revoked.')
        session.clear()
        return go('/login','Password updated.')
    require(g.user and uid()==data[0],'Sign in again.')
    from routes.member import confirm
    return confirm(k,data[2])
@auth.post('/logout')
def logout():
    session.clear()
    return redirect('/')
