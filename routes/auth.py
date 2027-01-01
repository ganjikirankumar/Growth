import hmac,time,smtplib,ssl
from email.message import EmailMessage
from flask import Blueprint
from werkzeug.security import generate_password_hash,check_password_hash
from models import *

auth=Blueprint('auth',__name__)
def history(event,user=None):
    insert('login_history',id=new(),uid=user,source=request.remote_addr,event=event,created=now())
def challenge(email,purpose,payload):
    require(val("SELECT count(*) FROM challenges WHERE email=? AND expires>?",email,int(time.time()))<5,"Too many codes. Try again in ten minutes.")
    run("DELETE FROM challenges WHERE expires<?",int(time.time()))
    code=f"{secrets.randbelow(1000000):06d}"
    cid=new()
    insert('challenges',id=cid,email=email,purpose=purpose,digest=hmac.digest(app.secret_key.encode(),(cid+code).encode(),'sha256').hex(),payload=seal(payload),expires=int(time.time())+600)
    if email:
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
def signed(user,remember):
    session.clear()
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
@auth.route('/register',methods=['GET','POST'])
def register():
    if app.config['PRODUCTION'] and not (os.getenv('RESEND_API_KEY') or os.getenv('SMTP_HOST')):
        return render_template('message.html',title='Registration opens soon',message='Email verification is being configured. You can browse the catalogue in the meantime.')
    if g.cfg.get('registration')=='off':raise Problem('Registration is closed.')
    if request.method=='POST':
        email=field('email').lower()
        mobile=field('mobile')
        require(re.fullmatch(r'[^@\s,;<>]+@[\w.-]+\.[a-z]{2,}',email) and re.fullmatch(r'[6-9]\d{9}',mobile),'Enter a valid email and Indian mobile number.')
        require(request.form.get('terms'),'Accept the terms to continue.')
        require(not one('SELECT id FROM users WHERE mobile=? OR email=?',mobile,email),'Mobile number or email already registered.')
        ref=field('ref',30,True).upper()
        sponsor=val("SELECT id FROM users WHERE code=? AND status='active'",ref)
        require(not ref or sponsor,'Invalid sponsor code.')
        return challenge(email,'register',[field('name',80),email,mobile,password(),sponsor or None])
    return render_template('auth.html',mode='register')
@auth.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        key=field('identity')
        u=one('SELECT * FROM users WHERE id=? OR mobile=? OR email=?',key.upper(),key,key.lower())
        if not u or u['status']!='active' or not check_password_hash(u['password'],field('password',128)):
            history('Failed login',u.get('id'))
            return go('/login','Invalid sign-in details or inactive account.')
        remember=bool(request.form.get('remember'))
        if u['role']!='member':return challenge(u['email'],'admin',[u['id'],u['version']])
        return signed(u,remember)
    return render_template('auth.html',mode='login')
@auth.route('/forgot',methods=['GET','POST'])
def forgot():
    if request.method=='POST':
        u=one("SELECT * FROM users WHERE email=? AND status='active'",field('email').lower())
        return challenge(u.get('email',''),'reset',[u.get('id'),u.get('version')])
    return render_template('auth.html',mode='forgot')
@auth.route('/verify',methods=['GET','POST'])
def verify():
    c=one('SELECT * FROM challenges WHERE id=?'+lock(),session.get('cid',''))
    require(c and c['expires']>time.time() and c['attempts']<5,'Code expired. Please start again.')
    k=c['purpose']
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
    if k=='admin':return signed(user,False)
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
