import unittest,tempfile,os,io,hmac,json
from unittest.mock import patch
from app import create_app
from models import db,init_schema,seed,val,one,run,summary,post,rows
from routes.auth import account,generate_password_hash
from routes.admin import owner,access
from PIL import Image

class GrowthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw='long-test-passphrase'
        cls.hashed=generate_password_hash(cls.pw)
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app=create_app(dict(TESTING=True,SHOW_PLANS=True,DATABASE=os.path.join(folder.name,'test.db'),SECRET_KEY='temp',WTF_CSRF_ENABLED=False,PRODUCTION=False,SESSION_COOKIE_SECURE=False,RZ_ID='rzp_test_fixture',RZ_SECRET='test-only',RZ_HOOK='fixture'))
        self.c=self.app.test_client()
        with self.app.app_context():
            init_schema()
            seed()
            self.owner=account('Owner','owner@example.org','9123456780',self.hashed,role='owner')
            self.sponsor=account('Sponsor','s@example.org','9123456781',self.hashed)
            self.buyer=account('Test','t@example.org','9123456782',self.hashed,self.sponsor)
            self.staff=account('Staff','f@example.org','9123456783',self.hashed,role='finance')
            db().commit()
    def as_user(self,u):
        with self.c.session_transaction() as s:
            s.clear()
            s.update(uid=u,v=0,since=2100000000)
    def get(self,url,expected=200):
        r=self.c.get(url)
        self.addCleanup(r.close)
        self.assertEqual(r.status_code,expected,url)
        return r
    def send(self,url,expected=302,**fields):
        r=self.c.post(url,data=fields)
        self.assertEqual(r.status_code,expected,(url,r.get_data(as_text=True).split('class="pre">')[-1][:150]))
        return r
    def otp(self,**kwargs):
        self.send('/verify',otp=self.app.extensions['code'],**kwargs)
    @patch.dict(os.environ,{'RESEND_API_KEY':'','SMTP_HOST':''})
    def test_hosted_sandbox(self):
        from routes.auth import authenticator,time
        import re
        self.app.config.update(PRODUCTION=True,LIVE=False)
        from models import insert,seal
        import secrets,base64
        key=base64.b32encode(secrets.token_bytes(20)).decode()
        with self.app.app_context():
            mid=account('Demo','old@sandbox.invalid','test-old',self.hashed)
            insert('sandbox_authenticators',uid=mid,secret=seal(key),last_step=0)
            db().commit()
        self.send('/login',identity=mid,password=self.pw)
        self.get('/dashboard')
        self.send('/logout')
        self.send('/forgot/legacy',email=mid)
        self.get('/verify')
        self.send('/verify',otp=authenticator(key).generate(int(time.time())+30).decode(),password=self.pw+'2',confirm=self.pw+'2')
        self.send('/login',identity=mid,password=self.pw+'2')
        self.get('/dashboard')
        self.send('/logout')
        with self.app.app_context():
            run("UPDATE users SET role='member' WHERE id=?",self.owner)
            db().commit()
        result=self.app.test_cli_runner().invoke(args=['sandbox-owner',mid])
        self.assertEqual(result.exit_code,0,result.output)
        self.send('/login',identity=mid,password=self.pw+'2')
        self.get('/verify')
        with patch('routes.auth.time.time',return_value=int(time.time())+90):
            self.assertEqual(self.send('/verify',otp=authenticator(key).generate(int(time.time())).decode()).location,'/admin')
            self.get('/admin')
    def plan(self,distribution='Daily'):
        self.as_user(self.owner)
        self.get('/admin/plans')
        fields=dict(action='save',name='Agriculture Growth',days='21',amount='1000',total='2500',cap='2',position='1',distribution=distribution)
        self.send('/admin/plans',**fields)
        with self.app.app_context():pid=val('SELECT id FROM plans ORDER BY created DESC LIMIT 1')
        self.get('/admin/plans?edit='+pid)
        self.send('/admin/plans',id=pid,action='Published')
        self.as_user(self.buyer)
        self.get('/plans')
        with self.app.app_context():revision=val('SELECT revision FROM plans WHERE id=?',pid)
        args=dict(id=pid,revision=revision,terms='on',nonce='A'*16)
        self.send('/plans',**args)
        self.send('/plans',**args)
        self.get('/my-plans')
        with self.app.app_context():
            self.assertEqual(val('SELECT count(*) FROM activations WHERE plan=?',pid),1)
            aid=val('SELECT id FROM activations WHERE plan=?',pid)
        return pid,aid

    def test_simulated_credits(self):
        from datetime import datetime,timedelta
        from services.simulation import sweep,balances
        daily,a=self.plan()
        end,b=self.plan('Completion')
        self.get('/admin/plans',403)
        self.send('/admin/activations',403,id=a,action='Approve')
        self.as_user(self.owner)
        self.get('/admin/activations')
        for aid in (a,b):self.send('/admin/activations',id=aid,action='Approve')
        self.send('/admin/activations',400,id=a,action='Approve')
        self.send('/admin/plans',id=daily,action='Archived')
        with self.app.app_context():
            start=datetime.fromisoformat(val('SELECT max(started) FROM activations'))
            run('UPDATE plans SET total=1')
            for i in (10,10):sweep(clock=start+timedelta(days=i))
            self.assertEqual(balances(self.buyer)['simulated'],119050)
            for i in (21,40):sweep(clock=start+timedelta(days=i))
            self.assertEqual(balances(self.buyer)['simulated'],500000)
            self.assertEqual(val('SELECT amount FROM simulated_credits WHERE activation=? AND day=21',a),11900)
            self.assertEqual(val('SELECT count(*) FROM simulated_credits'),22)
            self.assertEqual(val("SELECT count(*) FROM activations WHERE status='Completed'"),2)
            self.assertEqual(summary(self.buyer)['balance'],0)
            db().commit()
        self.as_user(self.buyer)
        self.assertIn(b'119.05',self.get('/my-plans').data)
        self.get('/wallet')

    def test_plan_controls(self):
        pid,aid=self.plan()
        self.send('/my-plans',id=aid)
        self.as_user(self.owner)
        self.send('/admin/plans',id=pid,action='Duplicate')
        with self.app.app_context():draft=val("SELECT id FROM plans WHERE status='Draft'")
        self.send('/admin/plans',400,id=pid,action='Delete')
        self.send('/admin/plans',id=draft,action='Delete')
        self.send('/admin/plans',id=pid,action='Disabled')
        self.as_user(self.buyer)
        self.send('/plans',400,id=pid,terms='1',revision='old')
        self.assertNotIn(b'Agriculture Growth',self.get('/plans').data)

    def test_recon(self):
        self.test_deposit_webhook()
        self.get('/deposit')
        self.get('/admin/settlements',403)
        self.as_user(self.staff)
        entry=dict(type='payment',entity_id='pay_test',amount=12000,credit=11700,debit=0,fee=300,tax=45,currency='INR',
                   settled=True,settled_at=1781000000,settlement_id='setl_1',settlement_utr='UTR1')
        with patch('services.payments.api',return_value=dict(items=[entry])):
            for i in range(2):self.send('/admin/settlements',day='2026-06-09',offset=0)
        self.assertIn(b'UTR1',self.get('/admin/settlements').data)
        self.get('/admin/reconciliation?export=csv')
        with self.app.app_context():
            self.assertEqual(val('SELECT sum(net) FROM settlements'),11700)
            self.assertEqual(summary(self.buyer)['purchase'],12000)

    def test_decisions_and_expiry(self):
        pid,aid=self.plan()
        self.as_user(self.owner)
        self.send('/admin/activations',400,id=aid,action='Reject')
        self.send('/admin/activations',id=aid,action='Reject',reason='Check simulation')
        self.as_user(self.buyer)
        self.assertIn(b'Check simulation',self.get('/my-plans').data)
        with self.app.app_context():rev=val('SELECT revision FROM plans WHERE id=?',pid)
        self.send('/plans',id=pid,nonce='B'*16,terms='on',revision=rev)
        with self.app.app_context():
            run("UPDATE activations SET created='2020-01-01T00:00:00+05:30' WHERE status='Pending'")
            db().commit()
        self.assertIn(b'Expired',self.get('/my-plans').data)
        with self.app.app_context():self.assertEqual(val("SELECT count(*) FROM activations WHERE status='Expired'"),1)

    def test_invited_owner(self):
        import hashlib,re,time,secrets
        from routes.auth import authenticator
        from models import insert
        invite=secrets.token_urlsafe(32)
        from models import save_setting
        with self.app.app_context():
            save_setting('admin_email_sha256',hashlib.sha256(b'new@example.org').hexdigest())
            run("UPDATE users SET role='member' WHERE id=?",self.owner)
            insert('challenges',id='first-owner',email='new@example.org',purpose='owner-invite',
                digest=hashlib.sha256(invite.encode()).hexdigest(),expires=int(time.time())+3600)
            db().commit()
        data=dict(name='New owner',email='new@example.org',password=self.pw,confirm=self.pw)
        self.as_user(self.staff)
        self.get('/admin',403)
        self.get('/owner-setup')
        self.send('/owner-setup',400,invitation='incorrect',**data)
        self.send('/owner-setup',invitation=invite,**data)
        key=re.search(rb'>([A-Z2-7]{32})</code>',self.get('/verify').data)[1].decode()
        self.assertEqual(self.send('/verify',otp=authenticator(key).generate(int(time.time())).decode()).location,'/admin')
        self.get('/admin')
        self.send('/admin/administrators',403,id=self.sponsor,action='manager')
        self.send('/logout')
        self.get('/owner-setup',404)
        with self.app.app_context():
            self.assertEqual(val("SELECT email FROM users WHERE role='owner'"),data['email'])
            self.assertFalse(val("SELECT count(*) FROM challenges WHERE id='first-owner'"))
        self.assertEqual(self.send('/login',identity=data['email'],password=self.pw).location,'/verify')
        self.assertIn(b'Authenticator code',self.get('/verify').data)

    def test_hidden_plans(self):
        self.app.config.update(SHOW_PLANS=False)
        for user in [self.buyer,self.owner]:
            self.as_user(user)
            for url in ['/plans','/my-plans','/admin/plans','/admin/activations']:
                self.get(url,302)
                self.send(url,404)
            for url in (['/admin'] if user==self.owner else ['/','/dashboard','/wallet']):
                page=self.get(url).data
                for label in (b'/my-plans',b'href="/plans',b'Simulated plan',b'Pending plans',b'/admin/plans',b'/admin/activations'):
                    self.assertNotIn(label,page)

    def test_live_plan_guard(self):
        from models import save_setting
        with self.app.app_context():
            save_setting('environment','live')
            db().commit()
        self.app.config['LIVE']=True
        self.as_user(self.owner)
        for url in ['/plans','/my-plans','/admin/activations','/admin/plans']:self.get(url,404)
        self.send('/deposit',400,amount=100)

    def test_rejected_withdrawal(self):
        from models import insert,now
        with self.app.app_context():
            post(self.buyer,12000,'Reward','sale')
            post(self.buyer,-10000,'Hold','W2')
            insert('verification_requests',id='V',uid=self.buyer,kind='UPI',status='Verified',created=now())
            insert('withdrawals',id='W2',uid=self.buyer,destination='V',amount=10000,fee=0,status='Pending',created=now())
            db().commit()
        self.as_user(self.owner)
        self.send('/admin/withdrawals',400,id='W2',action='Rejected')
        self.send('/admin/withdrawals',id='W2',action='Rejected',reason='Invalid test details')
        self.as_user(self.buyer)
        self.assertIn(b'Invalid test details',self.get('/withdraw').data)
        with self.app.app_context():self.assertEqual(summary(self.buyer)['eligible'],12000)

    def test_reward_not_purchase(self):
        with self.app.app_context():
            post(self.buyer,20000,'Reward','only-reward')
            db().commit()
        self.as_user(self.buyer)
        self.send('/cart/GR001',quantity=1)
        self.send('/cart',400,checkout='1',quote='13800',method='Wallet',address='123 Test Street')

    def test_signup_recovery(self):
        import re
        with self.app.app_context():ref=val('select code from users where id=?',self.sponsor)
        self.assertTrue(self.c.post('/register/referral',data={'ref':ref.lower()}).json['valid'])
        data=dict(username='Grower_1',mobile='9123456784',terms='yes',password='abcd1234',confirm='abcd1234',ref=ref)
        self.assertEqual(self.send('/register',**data).location,'/dashboard')
        key=re.search(rb'<code[^>]*>([^<]+)</code>',self.get('/dashboard').data)[1].decode()
        self.assertNotIn(key.encode(),self.get('/dashboard').data)
        self.assertIn(b'Unverified',self.get('/profile').data)
        with self.app.app_context():
            u=one('select * from users where mobile=?',data['mobile'])
            self.assertEqual(u['sponsor'],self.sponsor)
            self.assertNotEqual(u['password'],data['password'])
            self.assertTrue(u['id'] and u['code'])
            self.assertEqual(one('select * from wallets where id=?',u['id'])['balance'],0)
        self.send('/logout')
        self.get('/dashboard',302)
        for identity in ('grower_1','+919123456784','9123456784'):
            self.assertEqual(self.send('/login',identity=identity,password='abcd1234',remember='on').location,'/dashboard')
            self.get('/dashboard')
            self.send('/logout')
        for changed in [dict(username='NewMember'),dict(username='GROWER_1',mobile='9123456785')]:
            self.send('/register',400,**{**data,**changed})
        args=dict(identity='grower_1',password='new-pass',confirm='new-pass')
        self.send('/forgot/key',400,key='incorrect',**args)
        self.send('/forgot/key',key=key,**args)
        self.get('/dashboard')
        self.send('/logout')
        self.send('/forgot/key',400,key=key,**args)
        self.send('/login',identity=self.buyer,password=self.pw)
        self.send('/logout')
        self.send('/forgot/legacy',email='t@example.org')
        self.otp(password='another-password',confirm='another-password')
        self.send('/login',identity='t@example.org',password='another-password')
        self.get('/dashboard')

    def test_mobile_validation(self):
        page=self.get('/register').data
        for text in [b'authenticator',b'name="email"',b'OTP',b'Send SMS']:self.assertNotIn(text,page)
        valid=dict(username='Kiran_new',mobile='9876543210',terms='on',password='abcdefgh',confirm='abcdefgh')
        for change in [dict(mobile='1234567890'),dict(mobile='999'),dict(terms=''),dict(password='abc'),dict(confirm='abcdefgh1'),dict(ref='Invalid'),dict(username='<tag>')]:
            self.send('/register',400,**{**valid,**change})
        self.send('/register',400,**{**valid,'mobile':'5'})
        self.send('/register',429,**valid)
        with self.app.app_context():self.assertEqual(val('SELECT count(*) FROM mobile_accounts'),0)

    def test_assisted_recovery(self):
        self.send('/register',username='Flower',mobile='9123456790',terms='on',password=self.pw,confirm=self.pw)
        old=self.c
        self.c=self.app.test_client()
        self.send('/forgot',identity='9123456790')
        self.get('/forgot/request')
        args=dict(password='new-pass',confirm='new-pass')
        self.send('/forgot/request',400,**args)
        with self.app.app_context():rid=val('SELECT id FROM recovery_requests')
        requester=self.c
        self.c=self.app.test_client()
        self.as_user(self.staff)
        self.get('/admin/recovery',403)
        self.as_user(self.owner)
        self.assertIn(rid.encode(),self.get('/admin/recovery').data)
        self.send('/admin/recovery',400,id=rid,action='Approved')
        self.send('/admin/recovery',id=rid,action='Approved',verified='on',reference='review-123')
        self.send('/forgot/request',400,**args)
        self.c=requester
        self.send('/forgot/request',**args)
        self.get('/dashboard')
        self.send('/forgot/request',400,**args)
        self.c=old
        self.get('/dashboard',302)

    def test_new_member_financial_check(self):
        import re
        self.send('/register',username='Flower',mobile='9123456790',terms='on',password=self.pw,confirm=self.pw)
        key=re.search(rb'<code[^>]*>([^<]+)</code>',self.get('/dashboard').data)[1].decode()
        self.assertEqual(self.send('/verify-account',name='Test',kind='UPI',upi='test@bank').location,'/security-check')
        self.assertNotIn(b'name="key"',self.get('/security-check').data)
        self.send('/security-check',password='wrong')
        with self.app.app_context():self.assertEqual(val('SELECT count(*) FROM verification_requests'),0)
        self.send('/security-check',password=self.pw)
        with self.app.app_context():self.assertEqual(val('SELECT count(*) FROM verification_requests'),1)
        self.send('/security-check',400,password=self.pw)
        self.send('/verify-account',name='Test',kind='Bank',account='123456789',confirm='123456789',bank='Example',branch='City',ifsc='ABCD0123456')
        self.assertNotIn(b'name="key"',self.get('/security-check').data)
        self.send('/security-check',password=self.pw)
        with self.app.app_context():self.assertEqual(val("SELECT count(*) FROM verification_requests WHERE kind='Bank' AND status='Pending'"),1)

    def test_routes(self):
        for u in ['','login','register','forgot','info/Terms','products','products/GR001','health','sw.js','static/manifest.webmanifest']:self.get('/'+u)
        self.as_user(self.buyer)
        for u in 'dashboard team profile wallet earnings verify-account support notifications invite settings withdraw deposit history cart orders invite.svg api/v1/me'.split():self.get('/'+u)
        self.send('/support',subject='Test',message='Help')
        with self.app.app_context():tid=val('SELECT id FROM support_tickets')
        self.get('/ticket/'+tid)
        self.as_user(self.owner)
        for u in owner+sum(access.values(),[]):self.get('/admin/'+u)
        self.send('/ticket/'+tid,message='Reply',status='Resolved')
        self.get('/admin/users?export=csv')
        self.get('/admin/users?export=pdf')
    def test_admin(self):
        self.send('/login',identity=self.owner,password=self.pw)
        self.get('/admin',302)
        self.otp()
        self.get('/admin')
        self.send('/admin/administrators',id=self.sponsor,action='support')
        f=io.BytesIO()
        Image.new('RGB',(64,64)).save(f,'PNG')
        f.seek(0)
        self.send('/admin/products',name='Test seeds',spec='100 g',price='2.89',mrp='3',rate='4',stock='20',category='Seeds',description='Info',delivery='1 day',published='1',images=(f,'seed.png'))
        self.assertIn(b'Test seeds',self.get('/products').data)
        self.as_user(self.staff)
        self.get('/admin/products',403)
        self.send('/admin/products',403,name='no')
        self.as_user(self.buyer)
        self.get('/admin',403)
        self.send('/admin/users',403,action='active')
    def checkout(self,method='Reserve'):
        self.as_user(self.buyer)
        self.send('/cart/GR001',quantity=2)
        self.get('/cart')
        self.send('/cart',checkout='1',quote='22700',address='123 Test Street 500000',method=method)
        with self.app.app_context():return val('SELECT id FROM orders')
    def test_reservation(self):
        oid=self.checkout()
        self.get('/orders')
        self.get('/receipt/'+oid)
        self.as_user(self.sponsor)
        self.get('/receipt/'+oid,404)
        self.as_user(self.buyer)
        self.send('/orders',order=oid)
        self.send('/orders',400,order=oid)
        with self.app.app_context():
            self.assertEqual(val("SELECT stock FROM products WHERE id='GR001'"),25)
            self.assertEqual(val('SELECT count(*) FROM commissions'),0)
    def test_wallet(self):
        self.as_user(self.buyer)
        self.send('/cart/GR001',quantity=1)
        self.send('/cart',400,checkout='1',quote='13800',method='Wallet',address='123 Test Street')
        with self.app.app_context():
            post(self.buyer,14000,'Deposit','fixture')
            db().commit()
        self.send('/cart',checkout='1',quote='13800',method='Wallet',address='123 Test Street')
        with self.app.app_context():
            self.assertEqual(summary(self.buyer)['balance'],200)
            self.assertEqual(summary(self.buyer)['eligible'],0)
            oid=val('SELECT id FROM orders')
            lid=val('SELECT id FROM wallet_ledger LIMIT 1')
            with self.assertRaises(Exception):run('UPDATE wallet_ledger SET amount=1')
        self.get('/receipt/'+lid)
        self.as_user(self.owner)
        self.send('/admin/orders',id=oid,action='Refunded')
        self.send('/admin/orders',400,id=oid,action='Refunded')
        with self.app.app_context():self.assertEqual(summary(self.buyer)['balance'],14000)
    def remote(self,path,data=None):
        if path=='orders':return dict(id='order_test',currency='INR',amount=data['amount'],receipt=data['receipt'])
        if path=='orders/order_test':return dict(status='paid',currency='INR',amount_paid=self.amount)
        if path=='payments/pay_test':return dict(id='pay_test',order_id='order_test',status=self.status,captured=True,amount=self.amount,currency='INR',amount_refunded=self.amount if self.status=='refunded' else 0)
        if path=='payments/pay_test/refunds':return dict(items=[dict(status='processed',amount=self.amount,payment_id='pay_test',id='refund_test')])
        if path=='payments/pay_test/refund':
            self.status='refunded'
            return dict(status='processed',id='refund_test')
        raise AssertionError(path)
    def capture(self,tid):
        sig=hmac.digest(b'test-only',b'order_test|pay_test','sha256').hex()
        res=self.c.post('/api/create-order',json={'transaction_id':tid,'amount':self.amount})
        self.assertEqual(res.json,dict(order_id='order_test',amount=self.amount,currency='INR'))
        data=dict(transaction_id=tid,razorpay_order_id='order_test',razorpay_payment_id='pay_test')
        for invalid in [{},data,dict(data,razorpay_signature='0'*64),dict(data,razorpay_order_id='order_other',razorpay_signature=sig)]:
            self.assertEqual(self.c.post('/api/verify-payment',json=invalid).status_code,400)
        with self.app.app_context():self.assertEqual(val('SELECT status FROM payment_transactions'),'Pending')
        for _ in range(2):
            response=self.c.post('/api/verify-payment',json=dict(data,razorpay_signature=sig))
            self.assertTrue(response.json['success'])
    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_PAGE_ID='pl_test',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.hosted.guide_bytes',return_value=b'pdf')
    @patch('services.guide.guide_bytes',return_value=b'pdf')
    def test_hosted_sale(self,*mocks):
        self.as_user(self.buyer)
        self.assertIn(b'Continue to checkout',self.get('/guide').data)
        url='/downloads/gardening-guide'
        self.get(url,404)
        for _ in range(2):self.send('/guide/order',200,quote='19900')
        with self.app.app_context():
            self.assertEqual(val('SELECT count(*) FROM hosted_sales'),1)
            ref=val('SELECT ref FROM hosted_sales')
        def hook(payload,refund=False,valid=True):
            body=json.dumps(dict(account_id='merchant',event='refund.processed' if refund else 'payment.captured',payload={'refund' if refund else 'payment':dict(entity=payload)})).encode()
            sig=hmac.digest(b'x'*48,body,'sha256').hex() if valid else '0'*64
            response=self.c.post('/webhook/guide',data=body,content_type='application/json',headers={'X-Razorpay-Signature':sig})
            self.assertEqual(response.status_code,204 if valid else 403)
        payment=dict(id='pay_one',amount=19900,currency='INR',notes={'growth_order_reference':ref},captured=True,status='captured')
        hook(payment,valid=False)
        hook(dict(payment,id='pay_wrong',amount=1))
        hook(dict(payment,id='pay_unknown',notes={}))
        self.get(url,404)
        for _ in range(2):hook(payment)
        self.assertEqual(self.get(url).data,b'pdf')
        self.assertIn(url.encode(),self.get('/dashboard').data)
        self.as_user(self.sponsor)
        self.get(url,404)
        self.as_user(self.buyer)
        refund=dict(id='rfnd_one',payment_id='pay_one',status='processed',amount=19900,currency='INR')
        hook(refund,True)
        hook(payment)
        self.get(url,404)
        with self.app.app_context():
            self.assertEqual(val('SELECT count(*) FROM wallet_ledger'),0)
            self.assertEqual(val('SELECT count(*) FROM commissions'),0)
            self.assertEqual(val('SELECT state FROM hosted_sales'),'refunded')
    def test_public_guide_preview(self):
        for path in ('/guide','/products'):
            page=self.get(path).data
            self.assertIn(b'Growth Digital Gardening Guide',page)
            self.assertIn(b'Checkout for this guide is closed',page)
            self.assertNotIn(b'/cart/GDG01',page)
        self.get('/static/growth-guide.pdf',404)

    def test_gardening_guide(self):
        from services.guide import stage_guide
        from services.payments import sync
        self.amount,self.status=19900,'captured'
        url='/downloads/gardening-guide'
        with patch('services.guide.guide_bytes',return_value=b'%PDF-fixture'),patch('routes.shop.guide_bytes',return_value=b'%PDF-fixture'),patch('services.payments.api',self.remote):
            with self.app.app_context():
                self.assertTrue(stage_guide())
                self.assertFalse(stage_guide())
                self.assertEqual(val('SELECT published FROM products WHERE id=?','GDG01'),0)
                run("UPDATE products SET published=1 WHERE id='GDG01'")
                db().commit()
            self.as_user(self.buyer)
            self.get(url,404)
            self.send('/cart/GDG01',400,quantity=2)
            self.send('/cart/GDG01',quantity=1)
            self.assertNotIn(b'Delivery address',self.get('/cart').data)
            self.send('/cart',400,checkout='1',method='Wallet',quote='19900')
            self.send('/cart',checkout='1',method='Razorpay',quote='19900')
            self.get(url,404)
            with self.app.app_context():
                tid=val('SELECT id FROM payment_transactions')
                self.assertEqual(val('SELECT delivery FROM orders'),0)
            self.capture(tid)
            self.assertIn(url.encode(),self.get('/dashboard').data)
            self.assertEqual(self.get(url).data,b'%PDF-fixture')
            self.as_user(self.staff)
            self.get(url,404)
            self.as_user(self.buyer)
            self.status='refunded'
            with self.app.test_request_context():
                sync(tid,'pay_test')
                db().commit()
            self.get(url,404)
    def test_payment_and_refund(self):
        self.amount,self.status=22700,'captured'
        with patch('services.payments.api',self.remote):
            oid=self.checkout('Razorpay')
            with self.app.app_context():tid=val('SELECT id FROM payment_transactions')
            self.get('/pay/'+tid)
            self.capture(tid)
            self.as_user(self.owner)
            with self.app.app_context():
                cid=val('SELECT id FROM commissions')
                self.assertEqual(val('SELECT count(*) FROM commissions'),1)
            self.send('/admin/commissions',400,id=cid,action='Approve')
            for action in ('Processing','Shipped','Delivered'):self.send('/admin/orders',id=oid,action=action)
            self.send('/admin/commissions',id=cid,action='Approve')
            with self.app.app_context():self.assertEqual(summary(self.sponsor)['eligible'],890)
            self.send('/admin/payments',id=tid,action='refund')
            with self.app.app_context():
                self.assertEqual(summary(self.sponsor)['balance'],0)
                self.assertEqual(val('SELECT status FROM orders'),'Refunded')
    def test_deposit_webhook(self):
        self.amount,self.status=12000,'captured'
        self.as_user(self.buyer)
        with patch('services.payments.api',self.remote):
            self.send('/deposit',amount='120')
            with self.app.app_context():tid=val('SELECT id FROM payment_transactions')
            self.assertEqual(self.c.post('/api/create-order',json=dict(transaction_id=tid)).status_code,200)
            data=json.dumps({'event':'payment.captured','payload':{'payment':{'entity':self.remote('payments/pay_test')}}}).encode()
            url='/webhook/razorpay'
            self.assertEqual(self.c.post(url,data=data).status_code,403)
            for i in range(2):
                r=self.c.post(url,data=data,content_type='application/json',headers={'X-Razorpay-Signature':hmac.digest(b'fixture',data,'sha256').hex()})
                self.assertEqual(r.status_code,204)
            with self.app.app_context():
                self.assertEqual(summary(self.buyer)['balance'],12000)
                self.assertEqual(summary(self.buyer)['eligible'],0)
    def test_withdraw(self):
        self.as_user(self.buyer)
        for fields in [dict(kind='Identity',dob='1995-01-01',address='Test city',reference='TEST'),dict(kind='UPI',upi='sample@bank')]:
            self.send('/verify-account',name='Test',**fields)
            self.send('/security-check',password=self.pw)
        self.as_user(self.owner)
        with self.app.app_context():
            checks=rows('SELECT * FROM verification_requests')
            post(self.buyer,20000,'Reward','test-commission')
            db().commit()
        for v in checks:
            self.send('/admin/verification',id=v['id'],reference='Test only',action='Verified')
            if v['kind']=='UPI':dest=v['id']
        self.as_user(self.buyer)
        self.send('/withdraw',400,amount='250',destination=dest)
        self.send('/withdraw',amount='110',destination=dest)
        self.otp()
        with self.app.app_context():
            self.assertEqual(summary(self.buyer)['eligible'],9000)
            wid=val('SELECT id FROM withdrawals')
        self.send('/cancel/'+wid)
        self.send('/cancel/'+wid,400)
        with self.app.app_context():self.assertEqual(summary(self.buyer)['balance'],20000)
    def test_sale_rules(self):
        self.as_user(self.buyer)
        with self.app.app_context():
            from models import save_setting
            for k,v in [('cashback','200'),('promotion','100'),('bonus','300'),('threshold','100')]:save_setting(k,v)
            seller=val('SELECT code FROM users WHERE id=?',self.staff)
            db().commit()
        self.amount,self.status=22700,'captured'
        with patch('services.payments.api',self.remote):
            self.send('/cart/GR001',quantity=2)
            self.send('/cart',checkout='1',quote='22700',address='123 Test Street',method='Razorpay',seller=seller)
            with self.app.app_context():tid=val('SELECT id FROM payment_transactions')
            self.capture(tid)
            with self.app.app_context():
                self.assertEqual(val('SELECT count(*) FROM commissions'),4)
                self.assertEqual(val('SELECT sum(amount) FROM commissions WHERE uid=?',self.staff),1424)
                self.assertEqual(val('SELECT sum(amount) FROM commissions WHERE uid=?',self.buyer),534)
                self.assertEqual(val('SELECT count(*) FROM commissions WHERE uid=?',self.sponsor),0)
    def test_protected_checkout(self):
        import re
        self.app.config['WTF_CSRF_ENABLED']=True
        def submit(page,url=None,**fields):
            html=self.get(page).data
            token=re.search(b'name="csrf_token" value="([^"]+)"',html).group(1).decode()
            self.send(url or page,csrf_token=token,**fields)
        submit('/register',username='NewGrower',mobile='9123456789',password=self.pw,confirm=self.pw,terms='1')
        submit('/dashboard','/logout')
        submit('/login',identity='NewGrower',password=self.pw)
        submit('/products','/cart/GR001',quantity=1)
        submit('/cart',checkout='1',address='123 Test Garden Street',quote='13800',method='Reserve')
        fresh=create_app(dict(DATABASE=self.app.config['DATABASE'],TESTING=True))
        with fresh.app_context():
            self.assertEqual(val('SELECT count(*) FROM orders'),1)
            self.assertEqual(val('SELECT count(*) FROM wallet_ledger'),0)
    def test_live_separation(self):
        with self.assertRaises(RuntimeError):
            create_app(dict(LIVE=True,PRODUCTION=False))
        self.app.config['LIVE']=True
        self.get('/',503)
        self.app.config['LIVE']=False
        self.app.config['RZ_ID']='rzp_live_fixture'
        self.as_user(self.buyer)
        self.send('/deposit',400,amount=100)
    def test_queued_payout(self):
        from services import payouts
        from models import insert,now,seal
        self.app.config.update(X_ID='rzp_test_fixture',X_SECRET='fixture',X_HOOK='key',X_ACCOUNT='fixture',AUTO_PAYOUT=True)
        wid='W123456789ABCDEF0'
        with self.app.app_context():
            post(self.buyer,15000,'Reward','sample')
            post(self.buyer,-11000,'Hold',wid)
            insert('verification_requests',id='V1',uid=self.buyer,kind='UPI',label='UPI',status='Verified',payload=seal({'upi':'test@bank'}),created=now())
            insert('withdrawals',id=wid,uid=self.buyer,destination='V1',amount=11000,fee=100,reviewer=self.staff,status='Under review',created=now())
            db().commit()
        self.as_user(self.owner)
        calls=[]
        def remote(path,body=None,key=None):
            if path.startswith('fund_accounts/'):return dict(id='fa_test',vpa={'address':'test@bank'})
            if body:calls.append((body['amount'],key))
            return dict(id='pout_test',reference_id=wid,currency='INR',amount=10900,fund_account_id='fa_test',status='processed')
        with patch('services.payouts.fetch',remote):
            self.send('/admin/withdrawals',id=wid,action='Approved',fund='fa_test')
            with self.app.app_context():
                payouts.process()
                payouts.process()
                self.assertEqual(calls,[(10900,'growth-'+wid)])
                self.assertEqual(val('SELECT status FROM withdrawals'),'Completed')

    def test_external_payout(self):
        from models import insert,now,seal
        self.app.config.update(X_ID='rzp_test_fixture',X_SECRET='private-test',X_HOOK='webhook-test')
        with self.app.app_context():
            post(self.buyer,15000,'Reward','comm-fixture')
            post(self.buyer,-11000,'Hold','W1')
            insert('verification_requests',id='V1',uid=self.buyer,kind='UPI',label='UPI',status='Verified',payload=seal({'upi':'test@bank'}),created=now())
            insert('withdrawals',id='W1',uid=self.buyer,destination='V1',amount=11000,fee=100,status='Approved',created=now())
            db().commit()
        self.as_user(self.owner)
        transfer=dict(id='pout_fixture',reference_id='W1',currency='INR',amount=10900,fund_account_id='fa_fixture',status='processed')
        dest=dict(id='fa_fixture',vpa={'address':'wrong@bank'})
        def fetch(path):return transfer if path.startswith('payouts/') else dest
        fields=dict(action='reconcile',id='W1',payout_id='pout_fixture')
        with patch('services.payouts.fetch',fetch):
            self.send('/admin/withdrawals',400,**fields)
            dest['vpa']['address']='test@bank'
            self.send('/admin/withdrawals',**fields)
            with self.app.app_context():
                self.assertEqual(val('SELECT status FROM withdrawals'),'Completed')
                self.assertEqual(summary(self.buyer)['balance'],4000)
            transfer['status']='reversed'
            data=json.dumps({'event':'payout.reversed','payload':{'payout':{'entity':transfer}}}).encode()
            self.assertEqual(self.c.post('/webhook/razorpayx',data=data).status_code,403)
            for _ in range(2):
                r=self.c.post('/webhook/razorpayx',data=data,content_type='application/json',headers={'X-Razorpay-Signature':hmac.digest(b'webhook-test',data,'sha256').hex()})
                self.assertEqual(r.status_code,204)
            with self.app.app_context():
                self.assertEqual(val('SELECT status FROM withdrawals'),'Reversed')
                self.assertEqual(summary(self.buyer)['balance'],15000)
    def test_checkout_api(self):
        from services.payments import GatewayError
        import re
        path='/api/create-order'
        self.assertEqual(self.c.post(path,json={}).status_code,401)
        self.checkout('Razorpay')
        with self.app.app_context():tid=val('SELECT id FROM payment_transactions')
        data=dict(transaction_id=tid,amount=22700,currency='INR')
        for amount in [0,99,True,100,22700.0,'22700']:
            self.assertEqual(self.c.post(path,json=dict(data,amount=amount)).status_code,400)
        for code in (401,500):
            with patch('services.payments.api',side_effect=GatewayError(code)):
                self.assertEqual(self.c.post(path,json=data).status_code,code)
        self.as_user(self.sponsor)
        self.assertEqual(self.c.post(path,json=data).status_code,400)
        self.as_user(self.buyer)
        self.app.config.update(WTF_CSRF_ENABLED=True,RZ_HOOK='')
        page=self.get('/pay/'+tid).data
        self.assertNotIn(b'test-only',page)
        self.assertIn(b'checkout.razorpay.com/v1/checkout.js',page)
        token=re.search(b'name="csrf_token" value="([^"]+)"',page).group(1).decode()
        self.assertEqual(self.c.post(path,json=data).status_code,400)
        with patch('services.payments.api',side_effect=self.remote) as remote:
            for _ in range(2):
                self.assertEqual(self.c.post(path,json=data,headers={'X-CSRFToken':token}).status_code,200)
            remote.assert_called_once_with('orders',dict(amount=22700,currency='INR',receipt=tid))
    def test_uncaptured_payment(self):
        self.amount,self.status=22700,'authorized'
        self.checkout('Razorpay')
        with self.app.app_context():tid=val('SELECT id FROM payment_transactions')
        with patch('services.payments.api',self.remote):
            self.c.post('/api/create-order',json=dict(transaction_id=tid))
            sig=hmac.digest(b'test-only',b'order_test|pay_test','sha256').hex()
            payload=dict(razorpay_order_id='order_test',razorpay_payment_id='pay_test',razorpay_signature=sig)
            self.assertEqual(self.c.post('/api/verify-payment',json=payload).status_code,400)
        with self.app.app_context():
            self.assertEqual(val('SELECT status FROM orders'),'Pending')
            self.assertEqual(val('SELECT count(*) FROM commissions'),0)
    def test_csrf(self):
        self.app.config['WTF_CSRF_ENABLED']=True
        self.send('/login',400,identity='bad',password='bad')
    def test_real_manual(self):
        from models import now,insert,seal
        self.app.config.update(CASH_REQUESTS=True)
        self.as_user(self.sponsor)
        self.get('/admin/cash',403)
        self.assertIn(b'Withdrawable earnings',self.get('/wallet').data)
        self.get('/verify-account')
        self.send('/withdraw',400,amount=100,destination='REAL2')
        with self.app.app_context():
            for key,kind in [('REAL1','Identity'),('REAL2','UPI')]:
                insert('verification_requests',id=key,kind=kind,label=kind,uid=self.sponsor,status='Verified',payload=seal({'upi':'sample@bank'}),created=now())
            insert('hosted_sales',ref='sale1',uid=self.buyer,product='GR003',title='Tool',page='api:GR003',amount=50000,state='paid',payment='pay_sample',paid_at=now(),created=now(),updated=now())
            insert('shipments',ref='sale1',stage='Delivered',updated=now())
            db().commit()
        self.send('/withdraw',400,amount=100,destination='REAL2')
        self.as_user(self.owner)
        self.get('/admin/cash')
        self.get('/admin/withdrawals')
        details=dict(id='sale1',action='award',member=self.sponsor,confirmed='yes',amount='150',password=self.pw)
        self.send('/admin/cash',**details)
        self.send('/admin/cash',400,**details)
        self.as_user(self.sponsor)
        self.get('/withdraw')
        def reserve():
            self.send('/withdraw',amount=100,destination='REAL2')
            self.otp()
            self.send('/withdraw',400,amount=100,destination='REAL2')
            with self.app.app_context():return val("SELECT id FROM cash_requests WHERE status='Pending'")
        key=reserve()
        self.as_user(self.owner)
        self.send('/admin/cash',id=key,action='Rejected',unpaid='yes',reason='Review',password=self.pw)
        self.as_user(self.sponsor)
        key=reserve()
        self.as_user(self.owner)
        for action in ('Under review','Approved'):self.send('/admin/cash',id=key,action=action,password=self.pw)
        self.assertIn(b'sample@bank',self.get('/admin/cash?details='+key).data)
        paid=dict(id=key,action='Paid',reference='TEST123456',net='100',sent='yes',password=self.pw)
        self.send('/admin/cash',**paid)
        self.send('/admin/cash',400,**paid)
        self.as_user(self.sponsor)
        self.assertIn(b'TEST123456',self.get('/withdraw').data)
        self.send('/withdraw',400,amount=100,destination='REAL2')

    def test_manual_review(self):
        from models import insert,seal,now
        with self.app.app_context():
            post(self.buyer,30000,'Reward','sale')
            for kind in ('Identity','UPI'):
                insert('verification_requests',id=kind,uid=self.buyer,kind=kind,status='Verified',payload=seal(dict(name='Test',upi='sample@bank')),created=now())
            db().commit()
        for n in range(2):
            self.as_user(self.buyer)
            self.send('/withdraw',amount='110',destination='UPI')
            self.otp()
            with self.app.app_context():
                wid=val("SELECT id FROM withdrawals WHERE status='Pending'")
            url='/admin/withdrawals/'+wid
            self.get(url,403)
            self.as_user(self.staff)
            self.get(url,403)
            self.as_user(self.owner)
            self.send('/admin/withdrawals',id=wid,action='Under review')
            self.assertNotIn(b'sample@bank',self.get(url).data)
            self.send(url,action='claim')
            self.send(url,400,action='claim')
            self.assertIn(b'sample@bank',self.get(url).data)
            args=dict(action='paid',net='110',confirmed='yes',password=self.pw,reference='123456789012')
            self.send(url,400,**dict(args,net='99'))
            self.send(url,400 if n else 302,**args)
            if n:self.send(url,action='unpaid',password=self.pw,confirmed='yes',reason='No transfer')
            self.send(url,400,**args)
        self.as_user(self.buyer)
        self.assertIn(b'TEST-123456789012',self.get('/withdraw').data)
        with self.app.app_context():self.assertEqual(summary(self.buyer)['eligible'],19000)

    def event(self,kind,ident,amount=19900,result=204,**attrs):
        entity,state=kind.split('.')
        obj=dict(id=ident,amount=amount,currency='INR',status=state)
        obj.update(attrs)
        body=json.dumps(dict(account_id='merchant',event=kind,payload={entity:dict(entity=obj)})).encode()
        sig=hmac.digest(b'x'*48,body,'sha256').hex()
        self.assertEqual(self.c.post('/webhook/guide',data=body,content_type='application/json',headers={'X-Razorpay-Signature':sig}).status_code,result)

    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_PAGE_ID='pl_test',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.hosted.guide_bytes',return_value=b'pdf')
    def test_public_checkout(self,*mocks):
        from models import now
        self.app.config.update(PRODUCTION=True)
        for who in (self.buyer,self.sponsor):
            self.as_user(who)
            self.assertNotIn(b'test checkout',self.get('/cart').data)
            self.send('/cart/GR001',400,quantity=1)
            self.send('/buy/GR001',400)
            self.send('/guide/order',400,quote='100')
            self.assertIn(b'growth_order_reference=',self.send('/guide/order',200,quote='19900').data)
        with self.app.app_context():
            a,b=[r['ref'] for r in rows('SELECT ref FROM hosted_sales ORDER BY created')]
        self.assertNotEqual(a,b)
        self.send('/purchases/'+a+'/cancel',400)
        self.send('/purchases/'+b+'/cancel')
        self.event('payment.captured','pay_late',captured=True,notes=dict(growth_order_reference=b))
        self.send('/guide/order',200,quote='19900')
        with self.app.app_context():
            run("UPDATE hosted_sales SET created=? WHERE uid=? AND state='pending'",now(90000),self.sponsor)
            db().commit()
        self.assertIn(b'Expired',self.get('/purchases').data)
        self.as_user(self.buyer)
        notes=dict(growth_order_reference=a)
        self.event('payment.captured','pay_bad',captured=False,notes=notes,result=400)
        self.event('payment.captured','pay_badpage',payment_page_id='pl_other',captured=True,notes=notes)
        self.event('payment.failed','pay_first',notes=notes)
        self.assertIn(b'pay_first',self.get('/purchases').data)
        self.event('payment.captured','pay_second',method='upi',fee=120,captured=True,notes=notes)
        self.event('payment.captured','pay_extra',method='upi',captured=True,notes=notes)
        url='/purchases/'+a
        self.assertTrue(self.get(url+'/receipt').data.startswith(b'%PDF'))
        self.assertIn(b'Paid',self.get('/purchases').data)
        self.get('/admin/live-sales',403)
        self.as_user(self.sponsor)
        self.get(url+'/receipt',404)
        self.get(url+'/download',404)
        for _ in range(2):
            self.event('refund.processed','rfnd_A',9900,payment_id='pay_second')
            self.event('settlement.processed','setl_A',19780,fees=120,tax=15,utr='012345')
        self.as_user(self.staff)
        self.assertIn(b'setl_A',self.get('/admin/live-sales').data)
        self.assertIn(b'pay_second',self.get('/admin/live-sales?q=second&export=csv').data)
        self.assertNotIn(b'pay_second',self.get('/admin/live-sales?end=2000-01-01&export=csv').data)
        self.as_user(self.buyer)
        self.get(url+'/download')
        self.event('refund.processed','rfnd_B',10000,payment_id='pay_second')
        self.get(url+'/download',404)
        with self.app.app_context():
            self.assertEqual(val('SELECT count(*) FROM merchant_batches'),1)
            self.assertEqual(val("SELECT count(*) FROM guide_events WHERE outcome='review'"),3)
            self.assertEqual(val("SELECT count(*) FROM wallet_ledger"),0)

    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_WEBHOOK_SECRET='x'*48)
    def test_product_file_and_early_refund(self):
        self.as_user(self.owner)
        with self.app.app_context():
            from models import insert
            item=one("SELECT * FROM products WHERE id='GR001'")
            item.update(id='P01',name='PDF',price=25000,mrp=25000)
            insert('products',**item)
            insert('product_images',id='I01',product='P01',url='/static/images/1.webp')
            db().commit()
        path='/admin/hosted/P01'
        opts=dict(kind='digital',price='250',page='pl_fixedpage',approved='yes')
        self.send(path,400,**dict(opts,price='249'))
        def publish(version):
            self.send(path,**opts,file=(io.BytesIO(b'%PDF-1.4 '+version+b' %%EOF'),'document.pdf'))
        publish(b'original')
        self.as_user(self.buyer)
        self.send(path,403,action='disable')
        self.send('/buy/P01',200,quote='25000')
        with self.app.app_context():ref=val('SELECT ref FROM hosted_sales')
        self.as_user(self.owner)
        publish(b'new')
        self.send(path,action='disable')
        self.event('refund.processed','rfnd_first',100,payment_id='pay_doc')
        self.event('payment.captured','pay_doc',25000,notes=dict(growth_order_reference=ref),captured=True,amount_refunded=100)
        self.as_user(self.buyer)
        self.assertIn(b'original',self.get('/purchases/'+ref+'/download').data)
        self.send('/buy/P01',400)

    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.commerce.provider')
    def test_standard_shipping(self,provider):
        from models import insert
        self.app.config.update(RZ_ID='rzp_live_'+'fixture',RZ_SECRET='fixture')
        with self.app.app_context():
            p=one("SELECT * FROM products WHERE id='GR001'")
            p.update(id='P02',stock=1)
            insert('products',**p)
            insert('product_images',id='I2',product='P02',url='/static/images/2.webp')
            db().commit()
        self.as_user(self.owner)
        self.send('/admin/hosted/P02',kind='physical',price='89',mode='standard',approved='yes')
        self.as_user(self.buyer)
        details=dict(quote='8900',recipient='Buyer',mobile='9123456782',pin='524001',street='Test street',city='Nellore',district='Nellore',state='AP')
        self.send('/buy/P02',400,**dict(details,pin='0'))
        provider.side_effect=lambda path,data: dict(data,id='order_abc')
        response=self.send('/buy/P02',200,**details)
        self.assertIn(b'order_abc',response.data)
        with self.app.app_context():
            ref=val('SELECT ref FROM hosted_sales')
        url='/purchases/'+ref
        self.get(url+'/resume')
        self.assertEqual(provider.call_count,1)
        self.as_user(self.sponsor)
        self.send('/buy/P02',400,**details)
        self.send(url+'/check',400)
        self.as_user(self.buyer)
        sig=hmac.digest(b'fixture',b'order_abc|pay_captured','sha256').hex()
        fields=dict(razorpay_payment_id='pay_captured',razorpay_order_id='order_abc',razorpay_signature=sig)
        self.send(url+'/verify',400,**dict(fields,razorpay_signature='0'*64))
        provider.side_effect=None
        obj=dict(id='pay_captured',order_id='order_abc',amount=8900,method='upi',currency='INR',status='captured',captured=True)
        provider.return_value=dict(obj,status='authorized',captured=False)
        self.send(url+'/verify',**fields)
        self.get(url+'/receipt',404)
        provider.return_value=obj
        self.send(url+'/verify',**fields)
        self.event('payment.captured','pay_captured',8900,order_id='order_abc',captured=True)
        self.get(url+'/receipt')
        shipping='/admin/fulfil/'+ref
        self.get(shipping,403)
        self.as_user(self.owner)
        self.get('/admin/live-sales')
        self.assertIn(b'Test street',self.get(shipping).data)
        self.send(shipping,400,stage='Delivered')
        for stage in ('Packing','Shipped','Out for delivery','Delivered'):
            self.send(shipping,stage=stage,courier='Test courier',tracking='TEST112')
        self.send('/admin/refund-request/'+ref,reason='Returned',password=self.pw)
        self.as_user(self.buyer)
        self.assertIn(b'TEST112',self.get('/purchases').data)
        self.event('refund.processed','rfnd_test',8900,payment_id='pay_captured')
        self.assertIn(b'Refunded',self.get('/purchases').data)
        with self.app.app_context():self.assertEqual(val('SELECT count(*) FROM wallet_ledger'),0)

    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_PAGE_ID='pl_page',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.hosted.guide_bytes',return_value=b'pdf')
    @patch('services.commerce.provider')
    def test_paused_store(self,provider,*mocks):
        from models import insert,now
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_'+'fixture')
        self.as_user(self.buyer)
        self.send('/guide/order',400,quote='19900')
        self.assertNotIn(b'Continue to checkout',self.get('/guide').data)
        ref='G'+'A'*24
        with self.app.app_context():
            insert('guide_orders',ref=ref,uid=self.buyer,created=now(),state='pending',amount=19900,updated=now())
            init_schema()
            init_schema()
            self.assertEqual(val('SELECT count(*) FROM hosted_sales'),1)
        url='/purchases/'+ref
        self.get(url+'/resume',400)
        provider.return_value=dict(id='pay_historical',currency='INR',amount=19900,status='captured',captured=True,notes=dict(growth_order_reference=ref))
        obj=provider.return_value
        self.send('/admin/live-sales/reconcile',403)
        provider.return_value={'items':[dict(obj,id='pay_previous',status='failed',captured=False)]}
        self.as_user(self.owner)
        self.send('/admin/live-sales/reconcile')
        with self.app.app_context():self.assertEqual(val('SELECT state FROM hosted_sales'),'failed')
        self.as_user(self.buyer)
        provider.return_value=obj
        self.send(url+'/check',payment='pay_historical')
        self.get(url+'/download')
        self.event('refund.processed','rfnd_end',19900,payment_id='pay_historical')
        self.get(url+'/download',404)

    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.hosted.guide_bytes',return_value=b'pdf')
    @patch('services.commerce.provider')
    def test_private_preview(self,provider,*mocks):
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_'+'fixture')
        with self.app.app_context():
            run("UPDATE hosted_catalog SET page='api:GDG01'")
            db().commit()
        path='/admin/live-sales/guide-preview'
        self.as_user(self.buyer)
        self.send(path,403,quote='19900')
        self.as_user(self.staff)
        self.send(path,403,quote='19900')
        self.as_user(self.owner)
        self.send('/guide/order',400,quote='19900')
        self.assertIn(b'Prepare private',self.get('/admin/live-sales').data)
        provider.side_effect=lambda path,data: dict(data,id='order_check')
        for _ in range(2):self.assertIn(b'Open Razorpay checkout',self.send(path,200,quote='19900').data)
        self.assertEqual(provider.call_count,1)
        with self.app.app_context():ref=val('SELECT ref FROM hosted_sales')
        self.send('/purchases/'+ref+'/cancel')
        self.get('/purchases/'+ref+'/download',404)
    @patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_WEBHOOK_SECRET='x'*48)
    @patch('services.commerce.provider')
    def test_shipping_rates(self,provider):
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_'+'fixture')
        details=dict(recipient='Buyer',mobile='9123456782',pin='524001',street='Test street',city='Nellore',district='Nellore',state='Andhra Pradesh')
        for i,(price,total) in enumerate([(8900,13800),(19900,27800),(54900,61800),(24900,34800)],1):
            pid='GR00'+str(i)
            provider.side_effect=lambda path,data:dict(data,id='order_'+pid)
            url='/admin/stock/'+pid
            self.as_user(self.buyer)
            self.send(url,403,price=price,stock=1,confirm='yes')
            self.as_user(self.owner)
            self.get('/admin/products')
            self.send(url,400,price=price,stock=0,confirm='yes')
            self.send(url,price=price,stock=1,confirm='yes')
            self.as_user(self.buyer)
            path='/buy/'+pid
            self.send(path,400,quote=price,**details)
            if i!=3:self.send(path,400,quote=total,**dict(details,state='Kerala'))
            self.send(path,200,quote=total,**details)
            self.assertEqual(provider.call_args.args[1]['amount'],total)
            self.as_user(self.sponsor)
            self.send(path,400,quote=total,**details)
            self.as_user(self.owner)
            self.send('/admin/hosted/'+pid,action='disable')
