from flask import Blueprint
from models import *
from services.payments import start
from services.hosted import public_store
from services.guide import REFUND,TITLE,GUIDE,PRICE,guide_bytes,entitled,download

shop=Blueprint('shop',__name__)
policies={'About': 'Growth is operated by Ganji Kiran Kumar in Nellore, Andhra Pradesh, India. We publish an English digital gardening guide for home growers. Listings marked as samples are for browsing only.',
    'Terms': 'Growth is operated by Ganji Kiran Kumar in Nellore, Andhra Pradesh, India. Use your own account and keep your sign-in details private. Check the listing price in INR and the order reference before paying on Razorpay. Each guide purchase provides personal access through the purchasing account. Do not redistribute the PDF. Sample products, plan projections and simulated balances have no cash value.',
    'Privacy': 'Growth stores account and contact details, referrals, order history, support messages and security logs to provide access, deliver purchases, resolve disputes and protect accounts. Session cookies keep you signed in. Razorpay handles checkout and shares payment identifiers, amount, method and status for verification and refunds. Growth does not ask for your UPI PIN or store full card numbers. Hosting and database providers process service records. We retain records for service, security and applicable accounting obligations. Contact support for access, correction or deletion requests.',
    'Refund': 'Physical products may be returned unused and unopened within seven days of delivery. Contact support with your order ID. We offer free replacement or refund for damaged, defective or incorrect items. Please report plant damage within 24 hours where possible. We offer refunds for duplicate payments, failed delivery or defective files. Contact support with the order reference and Razorpay payment ID. We check the payment and delivery records and send eligible refunds to the original payment method through Razorpay. Bank processing time can vary. A full refund ends download access. Applicable consumer rights are unaffected.',
    'Shipping': 'Digital product delivery. The gardening guide is an English PDF. There is no shipping fee or physical shipment. Sign in and open My purchases to download within five minutes of verified payment. You can return to download again. If the link is missing after five minutes, contact support with your order and payment IDs before paying again. Sample items do not ship. Shipping per item for active listings: seeds INR 49 to Andhra Pradesh and Telangana in 4-7 days, tulsi INR 79 within Nellore city in 2-4 days, tools INR 69 to serviceable Indian PIN codes in 5-7 days, compost INR 99 in Andhra Pradesh in 4-7 days. Delivery times are estimates. We check courier coverage before dispatch and offer a full refund if delivery is unavailable.',
    'Cancellation': 'For paid physical orders contact support for free cancellation before dispatch. Cancel an unpaid order under My purchases before paying. Unpaid references expire after 24 hours. If debited, do not pay again or cancel the order. Contact support with the reference. Captured payments follow our refund policy.',
    'Commission': 'The gardening guide awards no cash commission. Joining, referrals alone, top-ups and simulated plans do not generate cash earnings.',
    'Withdrawal': 'Real withdrawals are closed. Only verified eligible sales earnings can qualify when enabled. Top-ups and simulated plan credits cannot be withdrawn. Never transfer money against a simulation.',
    'Risk disclosures': 'Growth offers no investments, interest or guaranteed income. Test amounts have no monetary value.',
    'Contact': 'For help, email growthcustomersupport@gmail.com or call +91 8114633216. Sign in to open a support ticket. Never share passwords or OTPs.'}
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
    return render_template('message.html',title='Shipping and digital delivery' if name=='Shipping' else name,message=('Growth is operated by Ganji Kiran Kumar in Nellore, Andhra Pradesh, India.\n\n' if name=='Contact' else '')+(g.cfg.get(name) or policies[name])+('\n\nSupport at growthcustomersupport@gmail.com or +91 8114633216.' if name in ('Privacy','Refund','Shipping','Cancellation','Terms') else ''))
@shop.get('/guide')
def guide_preview():
    if app.config['LIVE'] and gateway() and val('SELECT published FROM products WHERE id=?',GUIDE) and guide_bytes():
        return redirect('/products/'+GUIDE)
    return render_template('shop.html',guide_only=True,guide_title=TITLE,guide_price=val("SELECT price FROM hosted_catalog WHERE product=?",GUIDE) or PRICE,guide_refund=REFUND)

@shop.get('/products')
def catalog():
    term=request.args.get('q','').lower()
    cat=request.args.get('category','')
    items=[p for p in products() if term in (p['name']+' '+p['spec']).lower() and (not cat or cat==p['category'])]
    if request.args.get('sort')=='price':items.sort(key=lambda p:p['price'])
    return render_template('shop.html',items=items,guide_preview=not term and not cat and not any(i["id"]==GUIDE for i in items),guide_title=TITLE,guide_price=val("SELECT price FROM hosted_catalog WHERE product=?",GUIDE) or PRICE,guide_refund=REFUND,cats=rows('SELECT * FROM product_categories ORDER BY name'))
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
        require(not public_store(),'Use the approved checkout on the product listing.')
        product=one('SELECT * FROM products WHERE id=? AND published=1'+lock(),pid)
        n=number('quantity',1,99)
        if 'set' not in request.form:n+=val('SELECT quantity FROM cart_items WHERE uid=? AND product=?',uid(),pid)
        if pid==GUIDE:
            require(app.config['LIVE'] or app.testing,'Use checkout on the product page.')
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
        require(not public_store(),'Checkout is unavailable for sample items.')
        require(items and all(i['published'] and i['stock']>=i['quantity'] for i in items),'Some products are unavailable.')
        require(str(total)==field('quote'),'Prices changed. Review your cart.')
        method=field('method')
        require(method in ('Razorpay','Wallet','Reserve'),'Unknown payment method.')
        if has_guide:
            require(app.config['LIVE'] or app.testing,'Use checkout on the product page.')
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
            require(not public_store(),'Archived reservations cannot be paid. Open a current product listing.')
            run("UPDATE orders SET method='Razorpay' WHERE id=?",oid)
            return start(o['amount'],oid)
        restore(oid,'Cancelled')
        return go('/orders','Reservation cancelled.')
    return render_template('orders.html',orders=rows('SELECT o.*,t.id tx FROM orders o LEFT JOIN payment_transactions t ON t.order_id=o.id WHERE o.uid=? ORDER BY o.created DESC',uid()))
