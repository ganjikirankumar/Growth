from flask import Flask,send_from_directory,Response
import time,click
from config import Config
from models import *
from routes.auth import auth,account,generate_password_hash
from routes.mobile import mobile_auth
from routes.shop import shop
from routes.member import member
from routes.admin import admin
from services.payments import payments
from services.recharge import recharge,enabled as recharge_enabled,balance as purchase_credit
from services.commerce import commerce,opened,probe,credentials
from services.hosted import hosted,page as guide_page,listing,public_store
from services import payouts,simulation
from routes.plans import plans
from routes.settlements import reports

def create_app(overrides=None):
    site=Flask(__name__)
    site.config.from_object(Config)
    if overrides:site.config.update(overrides)
    site.config.setdefault('CASH_REQUESTS',bool(site.config['PRODUCTION'] and not site.config['LIVE'] and not site.config.get('AUTO_PAYOUT') and not site.testing))
    site.config.setdefault('SHOW_PLANS',False)
    @site.before_request
    def hidden_plans():
        if request.blueprint=='plans' and not site.config['SHOW_PLANS']:
            if request.method!='GET':abort(404)
            return redirect('/admin' if request.path.startswith('/admin/') else '/dashboard' if session.get('uid') else '/')
    for blueprint in (auth,mobile_auth,shop,member,admin,hosted,recharge,commerce,payments,plans,reports):site.register_blueprint(blueprint)
    site.jinja_env.filters['money']=money
    site.jinja_env.globals.update(recharge_enabled=recharge_enabled,purchase_credit=purchase_credit,live_listing=listing,public_store=public_store,guide_page=guide_page,auto_payout=payouts.automatic,wallet_enabled=wallet_enabled,gateway=gateway,payouts_enabled=payouts.enabled)
    if site.config['LIVE']:
        if not (site.config['PRODUCTION'] and site.config['RZ_ID'].startswith('rzp_live_') and site.config['RZ_SECRET'] and site.config['RZ_HOOK'] and os.getenv('GROWTH_MERCHANT_APPROVED')=='yes' and os.getenv('RESEND_API_KEY') and os.getenv('SMTP_FROM')):
            raise RuntimeError('Live checkout requires merchant approval, production settings, email and live payment credentials.')
    if site.config['PRODUCTION']:
        from werkzeug.middleware.proxy_fix import ProxyFix
        site.wsgi_app=ProxyFix(site.wsgi_app,x_for=1,x_proto=1)
    @site.before_request
    def load():
        g.user=None
        g.cfg={}
        g.count=0
        if request.endpoint in ('static','health','worker'):return
        g.cfg=settings()
        if (g.cfg.get('environment')=='live') != site.config['LIVE']:
            return 'Database and payment environments must match.',503
        if session.get('uid'):
            g.user=one("SELECT * FROM users WHERE id=? AND version=? AND status='active'",session['uid'],session.get('v'))
            if g.user and g.user['role']!='member' and g.cfg.get('admin_email_sha256'):
                if not admin_identity(g.user) or session.get('otp_uid')!=g.user['id']:
                    session.clear()
                    g.user=None
                    abort(403)
            if not g.user or time.time()-session.get('since',0)>(1209600 if session.permanent and g.user['role']=='member' else 7200):
                session.clear()
                g.user=None
        if request.endpoint in ('payments.create_order','payments.verify_payment') and not g.user:
            return {'error':'Please sign in again.'},401
        if g.user:g.count=val("SELECT sum(quantity) FROM cart_items WHERE uid=?",uid())
        if g.cfg.get('maintenance')=='on' and not (g.user and g.user['role']=='owner') and request.endpoint not in ('auth.login','auth.verify','auth.logout','hosted.receive','payments.hook','payments.payout_hook'):
            return 'Growth is under maintenance. Please return later.',503
    csrf.init_app(site)
    @site.before_request
    def limit_auth():
        if request.method!='POST' or (request.blueprint not in ('auth','mobile_auth','recharge') and request.endpoint not in ('member.cash_review','admin.manual_request','commerce.reconcile','commerce.recent','commerce.refund_request','hosted.preview')) or request.endpoint=='auth.logout':return
        from routes.auth import history
        action=request.endpoint
        limit=60 if action=='mobile_auth.check_referral' else 8 if action in ('mobile_auth.register','mobile_auth.recovery') else 30
        if pg():run('SELECT pg_advisory_xact_lock(?)',int(hashlib.sha256((request.remote_addr or 'local').encode()).hexdigest()[:15],16))
        if val('SELECT count(*) FROM login_history WHERE source=? AND created>? AND event=?',request.remote_addr,now(600),action)>=limit:
            return render_template('message.html',title='Please wait',message='Too many attempts. Try again in ten minutes.'),429
        history(action)
        # Keep unsuccessful attempts even if the following form transaction rolls back.
        db().commit()
        if not pg():db().execute('BEGIN IMMEDIATE')
    @site.after_request
    def finish(res):
        if 'db' in g:
            if res.status_code<400:
                g.db.commit()
                for email,msg in g.get('outbox',[]):
                    from services.mail import send_email
                    try:send_email(email,'Growth account update',msg)
                    except Exception:site.logger.warning('Email update could not be delivered')
            else:g.db.rollback()
        res.headers['X-Content-Type-Options']='nosniff'
        res.headers['X-Frame-Options']='DENY'
        res.headers['Referrer-Policy']='strict-origin-when-cross-origin'
        res.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' https://checkout.razorpay.com https://cdn.jsdelivr.net; frame-src https://*.razorpay.com; connect-src 'self' https://*.razorpay.com; img-src 'self' data: https://*.razorpay.com; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        if site.config['PRODUCTION']:res.headers['Strict-Transport-Security']='max-age=31536000'
        if request.endpoint!='static':res.headers['Cache-Control']='private, no-store'
        return res
    @site.teardown_appcontext
    def close(exc):
        if 'db' in g:g.db.close()
    @site.errorhandler(Problem)
    def problem(e):
        if 'db' in g:g.db.rollback()
        if request.endpoint in ('payments.hook','payments.payout_hook'):return 'Rejected',400
        return render_template('message.html',title='Please check your details',message=str(e)),400
    @site.get('/health')
    def health():
        return {'status':'online','mode':'live' if site.config['LIVE'] else 'sandbox','hosted_products':opened() and os.getenv('GUIDE_SALES')=='enabled'}
    @site.get('/health/db')
    def db_health():
        one("SELECT id FROM users LIMIT 1")
        return {'database':'ready','store_api':'verified' if credentials() and probe() else 'unavailable','checkout':'enabled' if opened() else 'closed'}
    @site.get('/sw.js')
    def worker():return send_from_directory('static','sw.js')
    @site.get('/media/<mid>')
    def media(mid):
        m=one('SELECT * FROM media WHERE id=?',mid)
        if not m or (m['private'] and (not g.user or (m['uid']!=uid() and g.user['role'] not in ('owner','support')))):abort(404)
        return Response(base64.b64decode(unseal(m['content'])),mimetype='image/webp')
    @site.cli.command('stage-guide')
    def stage():
        from services.guide import stage_guide
        if stage_guide():
            db().commit()
            click.echo('Unpublished guide staged.')
        else:click.echo('Guide already exists.')
    @site.cli.command('init')
    @click.option('--samples',is_flag=True)
    def setup(samples):
        init_schema()
        if samples and not site.config['PRODUCTION']:seed()
    @site.cli.command('prepare-live')
    def prepare_live():
        if not site.config['LIVE'] or not pg():raise click.ClickException('Set up a dedicated live PostgreSQL database.')
        for table in ('users','products','wallet_ledger','orders','withdrawals','payment_transactions','website_settings'):
            if val('SELECT count(*) FROM '+table):raise click.ClickException('Use a new, empty live database.')
        save_setting('environment','live')
        save_setting('registration','off')
        save_setting('gateway','off')
        db().commit()
    @site.cli.command('sandbox-catalogue')
    def catalogue():
        if not site.config['LIVE'] and not val('SELECT count(*) FROM products'):
            seed()
    @site.cli.command('owner')
    @click.option('--email',prompt=True)
    @click.option('--mobile',prompt=True)
    @click.password_option()
    def owner(email,mobile,password):
        if settings().get('admin_email_sha256'):raise click.ClickException('Use the restricted invitation.')
        if val("SELECT count(*) FROM users WHERE role='owner'"):raise click.ClickException('Owner exists.')
        if len(password)<14 or not re.fullmatch(r'[6-9]\d{9}',mobile) or not re.fullmatch(r'[^@\s,;<>]+@[\w.-]+\.[a-zA-Z]{2,}',email):raise click.ClickException('Check email, phone and password (14+ characters).')
        account('Growth Owner',email.lower(),mobile,generate_password_hash(password),role='owner')
        db().commit()
    @site.cli.command('sandbox-owner')
    @click.argument('member_id')
    def sandbox_owner(member_id):
        if settings().get('admin_email_sha256'):raise click.ClickException('Use the restricted invitation.')
        if site.config['LIVE'] or settings().get('environment')=='live':raise click.ClickException('Sandbox only.')
        if pg():run('LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE')
        if val("SELECT count(*) FROM users WHERE role='owner'"):raise click.ClickException('Owner exists.')
        if not run("""UPDATE users SET role='owner',version=version+1 WHERE id=? AND status='active'
            AND role='member' AND id IN (SELECT uid FROM sandbox_authenticators)""",member_id.upper()).rowcount:
            raise click.ClickException('An enrolled sandbox member ID is required.')
        audit('Initial sandbox owner '+member_id.upper())
        db().commit()
    simulation.install(site)
    return site
app=create_app()
if __name__=='__main__':
    with app.app_context():
        init_schema()
        if not pg() and not val('SELECT count(*) FROM products'):seed()
    print('Growth · http://127.0.0.1:'+str(app.config['PORT']),flush=True)
    if os.getenv('GROWTH_OPEN')=='1':
        import threading,webbrowser
        threading.Timer(1.5,lambda:webbrowser.open('http://127.0.0.1:'+str(app.config['PORT']))).start()
    app.run(host='127.0.0.1',port=app.config['PORT'],debug=False)
