import os,unittest
from unittest.mock import patch
import test_growth
from models import val,summary

@patch.dict(os.environ,GROWTH_PUBLIC_CHECKOUT='enabled',GUIDE_MERCHANT_ID='merchant',GUIDE_SALES='enabled',GUIDE_PAGE_ID='pl_test',GUIDE_WEBHOOK_SECRET='x'*48,GROWTH_PURCHASE_WALLET_APPROVED='yes')
@patch('services.commerce.provider')
class RechargeTests(unittest.TestCase):
    setUpClass=classmethod(test_growth.GrowthTests.setUpClass.__func__)
    setUp=test_growth.GrowthTests.setUp
    send=test_growth.GrowthTests.send
    get=test_growth.GrowthTests.get
    as_user=test_growth.GrowthTests.as_user
    event=test_growth.GrowthTests.event
    # Run the inherited suite under its normal settings separately.
    def prepare(self,provider,paused=False):
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_'+'fixture')
        self.as_user(self.buyer)
        self.get('/recharge')
        self.get('/admin/recharge-requests',403)
        self.send('/recharge',400,amount='50')
        provider.side_effect=lambda path,data:dict(data,id='order_credit')
        for _ in range(2):self.send('/recharge',200,amount='500')
        self.assertEqual(provider.call_count,1)
        with self.app.app_context():self.ref=val('SELECT ref FROM purchase_recharges')
        self.path='/admin/recharge-requests/'+self.ref
        self.send(self.path,403,action='approve')
        self.as_user(self.owner)
        self.send(self.path,400,password=self.pw,action='approve')
        self.event('payment.captured','pay_bad',100,order_id='order_credit',captured=True)
        if paused:os.environ['GROWTH_PURCHASE_WALLET_APPROVED']='no'
        for _ in range(2):self.event('payment.captured','pay_ok',50000,order_id='order_credit',captured=True)
        self.assertIn(b'Refund required' if paused else b'Successful',self.get('/admin/recharge-requests').data)
        with self.app.app_context():self.assertEqual(val('select count(*) from purchase_credit_entries'),0 if paused else 1)
        provider.side_effect=lambda path:dict(items=[]) if path.endswith('/refunds') else dict(id='pay_ok',amount=50000,currency='INR',status='captured',captured=True,amount_refunded=0,order_id='order_credit')
    def test_approve_credit(self,provider):
        self.prepare(provider)
        self.send(self.path,400,password='bad',action='approve')
        self.send(self.path,400,password=self.pw,action='approve')
        self.as_user(self.buyer)
        self.get('/wallet')
        self.get('/recharge')
        with patch('services.hosted.guide_bytes',return_value=b'pdf'):
            self.send('/guide/order',quote=19900,use_credit='yes')
            self.get('/purchases')
            self.get('/downloads/gardening-guide')
        with self.app.app_context():
            self.assertEqual(val('select sum(amount) from purchase_credit_entries'),30100)
            self.assertEqual(summary(self.buyer)['eligible'],0)
            order=val('select ref from hosted_sales')
        self.as_user(self.owner)
        self.get('/admin/live-sales')
        self.send('/admin/refund-request/'+order,password=self.pw,reason='Returned')
        for _ in range(2):self.event('refund.processed','rfnd_credit',50000,payment_id='pay_ok')
        with self.app.app_context():self.assertEqual(val('select sum(amount) from purchase_credit_entries'),0)
    def test_paused_capture(self,provider):
        self.prepare(provider,paused=True)
        self.send(self.path,400,password=self.pw,action='approve')
        self.assertIn(b'Refund required',self.get('/admin/recharge-requests').data)
        self.event('refund.processed','rfnd_credit',50000,payment_id='pay_ok')
        with self.app.app_context():
            self.assertEqual(val('select count(*) from purchase_credit_entries'),0)
            self.assertEqual(val('select state from purchase_recharges'),'Refunded')
    def test_pending_cancel(self,provider):
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_fixture')
        self.as_user(self.buyer)
        provider.side_effect=lambda path,data=None:dict(data,id='order_cancel') if data else dict(items=[])
        self.send('/recharge',200,amount=100)
        with self.app.app_context():ref=val('SELECT ref FROM purchase_recharges')
        url='/recharge/'+ref
        self.assertIn(b'Pending',self.get('/recharge').data)
        self.send(url+'/check',400,razorpay_order_id='order_cancel',razorpay_payment_id='pay_x',razorpay_signature='0'*64)
        self.send(url+'/cancel')
        self.assertIn(b'Cancelled',self.get('/recharge').data)
        self.event('payment.captured','pay_late',10000,order_id='order_cancel',captured=True)
        with self.app.app_context():self.assertEqual(val('SELECT count(*) FROM purchase_credit_entries'),0)

    def test_pending_reconcile(self,provider):
        from models import run,db,now
        from services.recharge import reconcile_pending
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_fixture')
        self.as_user(self.buyer)
        provider.side_effect=lambda path,data=None:dict(data,id='order_new') if data else dict(items=[dict(id='pay_new',order_id='order_new',amount=20000,status='captured',captured=True,currency='INR')])
        self.send('/recharge',200,amount=200)
        self.event('payment.failed','pay_try',20000,order_id='order_new')
        self.assertIn(b'Failed',self.get('/recharge').data)
        with self.app.app_context():
            self.assertEqual(val('SELECT count(*) FROM purchase_credit_entries'),0)
            run('UPDATE purchase_recharges SET updated=?',now(300))
            db().commit()
            reconcile_pending()
            reconcile_pending()
            self.assertEqual(val('SELECT after_paise FROM credit_snapshots'),20000)
        self.assertIn(b'Successful',self.get('/wallet').data)

    def test_disabled_credit(self,provider):
        self.app.config.update(PRODUCTION=True,RZ_ID='rzp_live_'+'fixture')
        self.as_user(self.buyer)
        with patch.dict(os.environ,GROWTH_PURCHASE_WALLET_APPROVED='no'):
            page=self.get('/recharge').data
            self.assertIn(b'Recharge not enabled',page)
            self.assertNotIn(b'Continue to Razorpay',page)
            self.assertIn(b'Recharge not enabled',self.get('/wallet').data)
            self.send('/recharge',400,amount=500)
            provider.assert_not_called()

