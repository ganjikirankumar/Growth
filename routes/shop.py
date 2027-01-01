from flask import Blueprint
from models import *
from services.payments import start
from services.guide import REFUND,TITLE,GUIDE,PRICE,guide_bytes,entitled,download

shop=Blueprint('shop',__name__)
policies={'About':'Growth brings seeds, plants and garden tools together in one shop. Members can share product referrals and follow eligible orders.','Terms':'This sandbox accepts test orders only. Do not send funds or enter real identity information. Use one account and keep sign-in codes private.','Privacy':'Growth stores your account, address, device request history and order records for service and security. Contact support for access, correction or deletion requests.','Refund':'Open a support ticket with your order ID. Eligible full refunds go back to the original payment method after review.','Shipping':'See the dispatch estimate on each listing. This sandbox does not ship orders.','Cancellation':'Request cancellation through Support before dispatch. A captured payment requires a verified refund.','Commission':'Only eligible product purchases can qualify. Discounts reduce the eligible amount. Delivery and approval are required. Refunds reverse rewards. Joining and deposits earn nothing.','Withdrawal':'Only cleared sales earnings may be requested. Identity and destination checks apply. No real money leaves this sandbox.','Risk disclosures':'Growth offers no investments, interest or guaranteed income. Test amounts have no monetary value.','Contact':'Sign in and open a support ticket for order or account assistance.'}
@shop.get('/downloads/gardening-guide')
@allowed()
def guide_download():
    return download(uid())

@shop.get('/')
def home():
    return render_template('home.html',items=products()[:4],banners=rows('SELECT * FROM banners ORDER BY created DESC LIMIT 6'))
@shop.get('/info/<name>')
def info(name):
    if name not in policies:abort(404)
    return render_template('message.html',title=name,message=g.cfg.get(name) or policies[name])
@shop.get('/guide')
def guide_preview():
    if app.config['LIVE'] and gateway() and val('SELECT published FROM products WHERE id=?',GUIDE) and guide_bytes():
        return redirect('/products/'+GUIDE)
    return render_template('shop.html',guide_only=True,guide_title=TITLE,guide_price=PRICE,guide_refund=REFUND)

@shop.get('/products')
def catalog():
    term=request.args.get('q','').lower()
    cat=request.args.get('category','')
    items=[p for p in products() if term in (p['name']+' '+p['spec']).lower() and (not cat or cat==p['category'])]
    if request.args.get('sort')=='price':items.sort(key=lambda p:p['price'])
    return render_template('shop.html',items=items,guide_preview=not term and not cat and not any(i["id"]==GUIDE for i in items),guide_title=TITLE,guide_price=PRICE,guide_refund=REFUND,cats=rows('SELECT * FROM product_categories ORDER BY name'))
@shop.get('/products/<pid>')
def detail(pid):
    p=one('SELECT * FROM products WHERE id=? AND published=1',pid)
    if not p:abort(404)
    return render_template('shop.html',p=p,images=rows('SELECT * FROM product_images WHERE product=? ORDER BY id',pid))
@shop.post('/cart/<pid>')
@allowed()
def change(pid):
    if 'remove' in request.form:run('DELETE FROM cart_items WHERE product=? AND uid=?',pid,uid())
    else:
        product=one('SELECT * FROM products WHERE id=? AND published=1'+lock(),pid)
        n=number('quantity',1,99)
        if 'set' not in request.form:n+=val('SELECT quantity FROM cart_items WHERE uid=? AND product=?',uid(),pid)
        if pid==GUIDE:
            require(app.config['LIVE'] or app.testing,'Use the hosted guide checkout.')
            require(n==1 and not entitled(uid()),'Only one copy per account. Check your dashboard for purchases.')
        require(product and n<=min(product['stock'],99),'This quantity is unavailable.')
        run('INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(uid,product) DO UPDATE SET quantity=excluded.quantity',uid(),pid,n)
    return go('/cart','Cart updated.')
@shop.route('/cart',methods=['GET','POST'])
@allowed()
def cart():
    user=one('SELECT * FROM users WHERE id=?'+lock(),uid())
    items=rows('SELECT p.*,c.quantity FROM cart_items c JOIN products p ON p.id=c.product WHERE c.uid=? ORDER BY p.id'+lock(),uid())
    if 'coupon' in request.form:session['coupon']=field('coupon',32,True).upper()
    code=session.get('coupon','')
    percent=val('SELECT discount FROM coupons WHERE code=? AND expires>=?',code,now()[:10])
    if code and not percent:
        session.pop('coupon',None)
        flash('Coupon invalid or expired.')
    subtotal=sum(i['quantity']*i['price'] for i in items)
    discount=subtotal*percent//100
    has_guide=any(i['id']==GUIDE for i in items)
    digital=has_guide and len(items)==1
    fee=0 if digital or subtotal>=99900 or not subtotal else 4900
    total=subtotal-discount+fee
    if 'checkout' in request.form:
        require(items and all(i['published'] and i['stock']>=i['quantity'] for i in items),'Some products are unavailable.')
        require(str(total)==field('quote'),'Prices changed. Review your cart.')
        method=field('method')
        require(method in ('Razorpay','Wallet','Reserve'),'Unknown payment method.')
        if has_guide:
            require(app.config['LIVE'] or app.testing,'Use the hosted guide checkout.')
            require(digital and items[0]['quantity']==1,'Check out the guide separately from physical products.')
            require(method=='Razorpay' and subtotal==PRICE and total==PRICE,'The guide requires a separate ₹199 Razorpay payment. Remove any coupon.')
            require(not entitled(uid()),'Your copy is already on your dashboard.')
            require(guide_bytes(),'The PDF is temporarily unavailable. No payment was taken.')
        if app.config['LIVE']:
            require((method=='Razorpay' and gateway()) or (method=='Wallet' and wallet_enabled()),'Only approved product checkout is available.')
        oid=new('O')
        status='Pending'
        if method=='Wallet':
            post(uid(),-total,'Purchase',oid)
            status='Payment confirmed'
        address='Dashboard PDF download' if digital else field('address',500)
        require(len(address)>=12,'Enter a full address.')
        insert('orders',id=oid,uid=uid(),amount=total,address=seal(address),delivery=fee,discount=discount,method=method,status=status,created=now())
        seller_code=field('seller',32,True).upper()
        require(not seller_code or g.cfg.get('referrals')!='off','Referrals disabled.')
        seller=val("SELECT id FROM users WHERE code=? AND status='active'",seller_code) if seller_code else None
        require(not seller_code or (seller and seller!=uid()),'Check the seller code. Self-referrals are unavailable.')
        rates={k:int(g.cfg.get(k,0)) for k in ('cashback','promotion','bonus')}
        require(max(i['rate'] for i in items)+sum(rates.values())<=10000,'Combined reward rates exceed the sale value. Contact support.')
        insert('commission_rules',order_id=oid,seller=seller,threshold=int(g.cfg.get('threshold',1000))*100,**rates)
        for i in items:
            run('UPDATE products SET stock=stock-? WHERE id=?',i['quantity'],i['id'])
            insert('order_items',order_id=oid,product=i['id'],name=i['name'],price=i['price'],rate=i['rate'],quantity=i['quantity'])
        run('DELETE FROM cart_items WHERE uid=?',uid())
        session.pop('coupon',None)
        notify(uid(),'Order '+oid+' · '+status)
        if method=='Wallet':
            from services.payments import reward
            reward(oid)
        if method=='Razorpay':return start(total,oid)
        return go('/orders','Order saved · '+status)
    address=unseal(user['address']) if user['address'] else ''
    return render_template('cart.html',**locals())
@shop.route('/orders',methods=['GET','POST'])
@allowed()
def orders():
    if request.method=='POST':
        from services.payments import restore
        oid=field('order')
        o=one("SELECT * FROM orders WHERE uid=? AND id=? AND status='Pending' AND method='Reserve'"+lock(),uid(),oid)
        require(o,'Reservation unavailable.')
        if 'pay' in request.form:
            run("UPDATE orders SET method='Razorpay' WHERE id=?",oid)
            return start(o['amount'],oid)
        restore(oid,'Cancelled')
        return go('/orders','Reservation cancelled.')
    return render_template('orders.html',orders=rows('SELECT o.*,t.id tx FROM orders o LEFT JOIN payment_transactions t ON t.order_id=o.id WHERE o.uid=? ORDER BY o.created DESC',uid()))
