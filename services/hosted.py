"""Razorpay-hosted sales. Only verified webhook events can grant an entitlement."""
import csv,hmac,os,re,secrets,hashlib,base64,io
from flask import Blueprint,Response,send_file
from models import *
from services.commerce import bind,opened,destination,credentials
from services.guide import GUIDE,TITLE,guide_bytes

hosted=Blueprint('hosted',__name__)
RATES={'GR001':(4900,'Andhra Pradesh and Telangana, 4-7 days'),
       'GR002':(7900,'Nellore city only, 2-4 days'),
       'GR003':(6900,'Serviceable Indian PIN codes, 5-7 days'),
       'GR004':(9900,'Andhra Pradesh, 4-7 days')}
SAMPLES=set(RATES)

@hosted.post('/admin/stock/<pid>')
@allowed('owner')
def activate_stock(pid):
    require(pid in RATES and field('confirm')=='yes','Confirm the physical stock and shipping terms.')
    stock=number('stock',1,100000)
    one('SELECT product FROM hosted_catalog WHERE product=?'+lock(),pid)
    p=one('SELECT * FROM products WHERE id=?'+lock(),pid)
    require(p and p['published'] and str(p['price'])==field('price') and credentials(),'Check publication, price and live keys.')
    require(not val("SELECT count(*) FROM hosted_sales WHERE product=? AND state='pending'",pid),'Resolve pending orders before changing available stock.')
    require(not val('SELECT active FROM hosted_catalog WHERE product=?',pid),'Already active. Use product editing for restocks.')
    run('UPDATE products SET stock=?,delivery=? WHERE id=?',stock,RATES[pid][1],pid)
    run('''INSERT INTO hosted_catalog(product,page,price,active,updated) VALUES(?,?,?,1,?)
           ON CONFLICT(product) DO UPDATE SET active=1,page=excluded.page,price=excluded.price,updated=excluded.updated,asset=NULL''',pid,'api:'+pid,p['price'],now())
    audit('Owner confirmed inventory '+pid+' '+str(stock))
    return go('/admin/products','Live product enabled with confirmed stock.')

def check_region(pid):
    if pid not in RATES:return
    state=field('state',60).casefold()
    pin=field('pin',6)
    ap=state in ('andhra pradesh','ap') and 515<=int(pin[:3])<=535
    ts=state in ('telangana','ts','tg') and 500<=int(pin[:3])<=509
    city=field('city',60).casefold()
    require({'GR001':ap or ts,'GR002':ap and city=='nellore' and pin.startswith('524'),'GR003':True,'GR004':ap}[pid],'Delivery area or PIN mismatch. '+RATES[pid][1])


def public_store():
    return app.config['PRODUCTION'] and not app.config['LIVE']

def ready(preview=False):
    return (opened() or (preview and g.user and g.user["role"]=="owner" and credentials())) and (app.testing or (pg() and app.config['PRODUCTION'])) and os.getenv('GUIDE_SALES')=='enabled' and len(os.getenv('GUIDE_WEBHOOK_SECRET',''))>=32 and bool(os.getenv('GUIDE_MERCHANT_ID'))

def listing(pid,reserved=False,preview=False):
    if not ready(preview):return {}
    rec=one('SELECT * FROM hosted_catalog WHERE product=? AND active=1',pid)
    if not rec:return {}
    if pid==GUIDE:
        rec.update(title=TITLE,image='/static/images/guide-cover.webp',page=rec['page'] or os.getenv('GUIDE_PAGE_ID',''))
        if rec['asset']=='guide' and not guide_bytes():return {}
    else:
        p=one("""SELECT name,price,stock,(SELECT url FROM product_images WHERE product=p.id ORDER BY id LIMIT 1) image
                 FROM products p WHERE id=? AND published=1""",pid)
        if not p or p['price']!=rec['price'] or not p['image'] or (not rec['asset'] and not reserved and not p['stock']):return {}
        rec.update(title=p['name'],image=p['image'])
        if pid in RATES:
            if rec['asset'] or rec['page']!='api:'+pid:return {}
            rec['shipping'],rec['area']=RATES[pid]
            rec['price']+=rec['shipping']
    if rec['page']=='api:'+pid:
        if not credentials():return {}
        rec['url']='/guide' if pid==GUIDE else '/products/'+pid
        return rec
    if not re.fullmatch('pl_[a-zA-Z0-9]+',rec['page'] or ''):return {}
    rec['url']='https://pages.razorpay.com/'+rec['page']+'/view'
    return rec

def page():
    if 'guide_url' not in g:g.guide_url=listing(GUIDE).get('url','')
    return g.guide_url

def owned(user):
    return bool(val("SELECT count(*) FROM hosted_sales WHERE uid=? AND product=? AND state='paid'",user,GUIDE))

def asset_bytes(asset):
    if asset=='guide':return guide_bytes()
    rec=one('SELECT body,digest FROM digital_assets WHERE id=?',asset)
    if not rec:return None
    data=base64.b64decode(unseal(rec['body']))
    return data if hashlib.sha256(data).hexdigest()==rec['digest'] else None

@hosted.post('/admin/hosted/<pid>')
@allowed('owner')
def configure(pid):
    prev=one('SELECT * FROM hosted_catalog WHERE product=?'+lock(),pid)
    if request.form.get('action')=='disable':
        run('UPDATE hosted_catalog SET active=0 WHERE product=?',pid)
        audit('Closed hosted checkout '+pid)
        return go('/admin/products','Checkout disabled. Existing purchases remain available.')
    require(pid not in SAMPLES,'Confirm physical inventory first.')
    p=one('SELECT * FROM products WHERE id=?'+lock(),pid) if pid!=GUIDE else prev
    require(p and request.form.get('approved')=='yes','Confirm product approval and the fixed Razorpay price.')
    price=number('price',100,100000000,100)
    require(pid==GUIDE or price==p['price'],'Match the current product price.')
    page_id='api:'+pid if request.form.get('mode')=='standard' else field('page',60)
    require(page_id=='api:'+pid or re.fullmatch('pl_[A-Za-z0-9]{6,48}',page_id),'Use the Razorpay Payment Page ID starting with pl_.')
    require(not val('SELECT count(*) FROM hosted_catalog WHERE page=? AND product<>?',page_id,pid)
        and (page_id=='api:'+pid or not val('SELECT count(*) FROM hosted_sales WHERE page=? AND (product<>? OR amount<>?)',page_id,pid,price))
        and (page_id!=os.getenv('GUIDE_PAGE_ID') or (pid==GUIDE and price==19900)),'Use a dedicated fixed-price page for each product and price.')
    asset=prev.get('asset')
    if pid!=GUIDE and field('kind')=='physical':asset=None
    else:
        f=request.files.get('file')
        if f:
            raw=f.read(4*1024*1024+1)
            require(0<len(raw)<=4*1024*1024 and raw.startswith(b'%PDF-') and b'%%EOF' in raw[-1024:],'Choose a valid PDF up to 4 MB.')
            asset=new('F')
            insert('digital_assets',id=asset,body=seal(base64.b64encode(raw).decode()),digest=hashlib.sha256(raw).hexdigest(),created=now())
        require(asset and asset_bytes(asset),'Upload a PDF for digital delivery.')
    run("""INSERT INTO hosted_catalog(product,page,price,asset,active,updated) VALUES(?,?,?,?,1,?)
           ON CONFLICT(product) DO UPDATE SET page=excluded.page,price=excluded.price,asset=excluded.asset,active=1,updated=excluded.updated""",
        pid,page_id,price,asset,now())
    audit('Configured hosted page '+pid+' '+page_id+' '+str(price))
    return go('/admin/products','Page configured. Only published listings with matching prices can be purchased.')

def close_order(row,state):
    if row['state']!='pending':return
    run('UPDATE hosted_sales SET state=?,updated=? WHERE ref=?',state,now(),row['ref'])
    if not row['asset']:run('UPDATE products SET stock=stock+1 WHERE id=?',row['product'])
    audit('Order '+state+' '+row['ref'])

def expire(user=None):
    sql="SELECT * FROM hosted_sales WHERE state='pending' AND created<?"
    params=[now(86400)]
    if user:sql+=' AND uid=?';params.append(user)
    for row in rows(sql+' ORDER BY ref'+lock(),*params):close_order(row,'expired')

@hosted.post('/guide/order',defaults={'pid':GUIDE})
@hosted.post('/buy/<pid>')
@allowed()
def order(pid):
    who=uid()
    one('SELECT id FROM users WHERE id=?'+lock(),who)
    expire(who)
    one('SELECT product FROM hosted_catalog WHERE product=?'+lock(),pid)
    preview=request.endpoint=='hosted.preview'
    sale=listing(pid,preview=preview,reserved=bool(val("SELECT count(*) FROM hosted_sales WHERE uid=? AND product=? AND state='pending'",who,pid)))
    require(sale,'Checkout is closed. Review your purchases before trying again.')
    if preview:require(pid==GUIDE and sale['page']=='api:'+GUIDE and sale['asset'] and sale['price']==19900,'Check the approved guide configuration.')
    if sale['asset'] and one("SELECT ref FROM hosted_sales WHERE uid=? AND product=? AND state='paid'",who,pid):
        return redirect('/purchases')
    require(field('quote')==str(sale['price']),'Price changed. Review the listing.')
    row=one("SELECT * FROM hosted_sales WHERE uid=? AND product=? AND state='pending'"+lock(),who,pid)
    if row:
        require(row['amount']==sale['price'] and row['page']==sale['page'],'This price has changed. Review your open order under Purchases.')
    else:
        address=None
        if not sale['asset']:
            dest=destination()
            check_region(pid)
            require(len(dest)>=12 and re.search(r'[1-9][0-9]{5}',dest),'Enter the delivery address and six-digit PIN.')
            require(run('UPDATE products SET stock=stock-1 WHERE id=? AND published=1 AND price=? AND stock>0',pid,sale['price']-sale.get('shipping',0)).rowcount,'Out of stock or price changed.')
            address=seal(dest)
        ref='G'+secrets.token_hex(12).upper()
        row=dict(ref=ref,uid=who,product=pid,title=sale['title'],image=sale['image'],page=sale['page'],amount=sale['price'],asset=sale['asset'],address=address,state='pending',created=now(),updated=now())
        insert('hosted_sales',**row)
        audit('Created hosted order '+ref)
        if request.form.get('use_credit')=='yes':
            from services.recharge import spend
            return spend(row)
    if request.form.get('use_credit')=='yes':raise Problem('Resolve the existing unpaid order in My purchases first.')
    return checkout(row)

@hosted.post('/admin/live-sales/guide-preview')
@allowed('owner')
def preview():
    audit('Owner opened private guide verification')
    return order(GUIDE)

def checkout(row):
    provider_order=bind(row)
    return render_template('guide_order.html',provider_order=provider_order,key=app.config['RZ_ID'] if provider_order else '',sale=row,reference=row['ref'],url='https://pages.razorpay.com/'+row['page']+'/view?growth_order_reference='+row['ref'])

@hosted.post('/purchases/<ref>/cancel')
@allowed()
def cancel(ref):
    row=one("SELECT * FROM hosted_sales WHERE ref=? AND uid=? AND state='pending'"+lock(),ref,uid())
    require(row,'Only unpaid pending orders can be cancelled.')
    close_order(row,'cancelled')
    return go('/purchases','Order cancelled. If debited, contact support before paying again.')

@hosted.get('/purchases/<ref>/resume')
@allowed()
def resume(ref):
    expire(uid())
    row=one("SELECT * FROM hosted_sales WHERE ref=? AND uid=? AND state='pending'"+lock(),ref,uid())
    if not row:return redirect('/purchases')
    item=listing(row['product'],reserved=True)
    require(item and item['page']==row['page'] and item['price']==row['amount'],'Checkout changed. Please contact support.')
    return checkout(row)

@hosted.get('/purchases/<ref>/download')
@allowed()
def download(ref):
    row=one("SELECT asset FROM hosted_sales WHERE uid=? AND ref=? AND state='paid' AND asset IS NOT NULL",uid(),ref)
    if not row:abort(404)
    data=asset_bytes(row['asset'])
    require(data,'Delivery unavailable. Please contact support with your order reference.')
    return send_file(io.BytesIO(data),mimetype='application/pdf',as_attachment=True,download_name='Growth-'+ref+'.pdf',conditional=False)

@hosted.get('/purchases/<ref>/receipt')
@allowed()
def receipt(ref):
    row=one("SELECT * FROM hosted_sales WHERE uid=? AND ref=? AND state IN ('paid','refunded')",uid(),ref)
    if not row:abort(404)
    from routes.member import pdf
    return pdf('Receipt '+ref,['Growth | Ganji Kiran Kumar | Nellore, Andhra Pradesh, India',row['title'],
        'Payment ID '+row['payment'],'INR %.2f via %s'%(row['amount']/100,row['method'] or 'Razorpay'),
        'Verified '+str(row['paid_at'] or row['updated'])+' IST','Status '+row['state'].title(),
        'Refunded INR %.2f'%(row['refunded']/100),'growthcustomersupport@gmail.com | +91 8114633216'],hosted=True)

@hosted.get('/purchases')
@allowed()
def purchases():
    expire(uid())
    sales=rows('''SELECT s.*,b.provider_order,d.stage,d.tracking,d.courier,(SELECT id FROM hosted_attempts WHERE ref=s.ref ORDER BY created DESC LIMIT 1) last_failed_id
        FROM hosted_sales s LEFT JOIN checkout_bindings b ON b.ref=s.ref LEFT JOIN shipments d ON d.ref=s.ref WHERE s.uid=? ORDER BY s.created DESC''',uid())
    for sale in sales:
        if sale['stage']:sale['history']=rows('SELECT stage,created FROM shipping_history WHERE ref=? ORDER BY created',sale['ref'])
    return render_template('purchases.html',section='purchases',sales=sales,can_check=credentials(),can_pay=opened())

def safe_amount(n):
    return n if type(n)==int and 0<=n<=10**14 else None

def reference(obj):
    notes=obj.get('notes') or {}
    if not isinstance(notes,dict):return None
    fields=[v for k,v in notes.items() if re.sub('[^a-z0-9]','',k.lower())=='growthorderreference']
    if len(fields)==1 and isinstance(fields[0],str) and re.fullmatch('G[A-F0-9]{24}',fields[0]):return fields[0]

@hosted.post('/webhook/guide')
@csrf.exempt
def receive():
    key=os.getenv('GUIDE_WEBHOOK_SECRET','')
    merchant=os.getenv('GUIDE_MERCHANT_ID','')
    sig=request.headers.get('X-Razorpay-Signature','')
    if len(key)<32 or not merchant or not re.fullmatch('[0-9a-f]{64}',sig):abort(403)
    body=request.get_data()
    if len(body)>262144:abort(413)
    if not hmac.compare_digest(hmac.digest(key.encode(),body,'sha256').hex(),sig):abort(403)
    event=request.get_json(silent=True)
    if not isinstance(event,dict) or event.get('account_id')!=merchant:abort(403)
    return process(event)

def process(event):
    kind=event.get('event')
    if kind not in ('payment.captured','payment.failed','refund.processed','settlement.processed'):return '',204
    entity,status=kind.split('.')
    try:
        obj=event['payload'][entity]['entity']
        ident=obj['id']
        amount=safe_amount(obj['amount'])
        if not amount or obj['currency']!='INR' or obj['status']!=status:abort(400)
        if not isinstance(ident,str) or not re.fullmatch({'payment':'pay_','refund':'rfnd_','settlement':'setl_'}[entity]+'[a-zA-Z0-9]{1,64}',ident):abort(400)
        if entity=='settlement':
            run('INSERT INTO merchant_batches VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING',ident,amount,safe_amount(obj.get('fees')),safe_amount(obj.get('tax')),str(obj.get('utr') or '')[:80],now())
            return '',204
        payment=obj['payment_id'] if entity=='refund' else ident
        if not isinstance(payment,str) or not re.fullmatch('pay_[a-zA-Z0-9]{1,64}',payment):abort(400)
        if status=='captured' and obj['captured'] is not True:abort(400)
    except (KeyError,TypeError):abort(400)
    if pg():run('SELECT pg_advisory_xact_lock(?)',int(hashlib.sha256(payment.encode()).hexdigest()[:15],16))
    eid='failed-'+ident if status=='failed' else ident
    if not run("INSERT INTO guide_events VALUES(?,?,?,?,'review',?) ON CONFLICT DO NOTHING",eid,payment,kind,amount,now()).rowcount:return '',204
    def matched():
        run("UPDATE guide_events SET outcome='matched' WHERE event_id=?",eid)
        return '',204
    refunds=val("SELECT sum(amount) FROM guide_events WHERE payment=? AND kind='refund.processed'",payment)
    from services.recharge import handle
    result=handle(obj,status,payment,refunds)
    if result is not None:return matched() if result else ('',204)
    if entity=='refund':
        row=one('SELECT * FROM hosted_sales WHERE payment=?'+lock(),payment)
        if not row or refunds>row['amount']:return '',204
        full=refunds==row['amount']
        run('UPDATE hosted_sales SET refunded=?,state=?,updated=? WHERE ref=?',refunds,'refunded' if full else 'paid',now(),row['ref'])
        notify(row['uid'],('Refund' if full else 'Partial refund')+' processed for '+row['ref'])
        return matched()
    ref=reference(obj)
    provider_order=obj.get('order_id')
    bound=val('SELECT ref FROM checkout_bindings WHERE provider_order=?',provider_order) if isinstance(provider_order,str) else None
    if bound:
        if ref and ref!=bound:return '',204
        ref=bound
    if not ref:return '',204
    row=one('SELECT * FROM hosted_sales WHERE ref=?'+lock(),ref)
    if not row or row['amount']!=amount:return '',204
    if row['page'].startswith('api:') and not bound:return '',204
    notes=obj.get('notes') or {}
    if not isinstance(notes,dict):return '',204
    if bound and (row['page']!='api:'+row['product'] or notes.get('product',row['product'])!=row['product']):return '',204
    page_id=obj.get('payment_page_id') or notes.get('payment_page_id')
    if page_id and page_id!=row['page']:return '',204
    method=str(obj.get('method') or 'Razorpay')[:32]
    if status=='failed':
        insert('hosted_attempts',id=payment,ref=ref,method=method,created=now())
        if row['state']=='pending':
            run('UPDATE hosted_sales SET method=? WHERE ref=?',method,ref)
            close_order(row,'failed')
            notify(row['uid'],'Payment failed for '+ref+'. Check your bank before retrying.')
        return matched()
    if row['state'] not in ('pending','failed') or refunds>amount:return '',204
    reported=safe_amount(obj.get('amount_refunded',0))
    if reported is None or reported>refunds:abort(409)
    if row['created']<now(86400):
        close_order(row,'expired')
        return '',204
    if row['state']=='failed':
        if one("SELECT ref FROM hosted_sales WHERE uid=? AND product=? AND state IN ('paid','pending')",row['uid'],row['product']):return '',204
        if not row['asset'] and not run('UPDATE products SET stock=stock-1 WHERE id=? AND stock>0',row['product']).rowcount:return '',204
    fee=safe_amount(obj.get('fee'))
    stamp=now()
    run("""UPDATE hosted_sales SET payment=?,state=?,paid_at=?,updated=?,method=?,fee=?,tax=?,refunded=? WHERE ref=?""",
        payment,'refunded' if refunds==amount else 'paid',stamp,stamp,method,fee,safe_amount(obj.get('tax')),refunds,ref)
    if refunds:run("UPDATE guide_events SET outcome='matched' WHERE kind='refund.processed' AND payment=?",payment)
    notify(row['uid'],('Refund recorded. ' if refunds==amount else 'Payment verified. ')+'See Purchases for '+ref)
    audit('Verified hosted order '+ref)
    return matched()

@hosted.get('/admin/live-sales')
@allowed('owner','finance')
def report():
    expire()
    q=request.args.get('q','').strip().lower()[:120]
    start=request.args.get('start') or ''
    end=request.args.get('end') or '9999'
    data=rows("""SELECT s.ref,s.product,s.title,s.uid,u.name,u.mobile,s.amount,s.state,s.payment,s.method,
        s.created,s.paid_at,s.refunded,s.fee,s.tax,s.address,
        (SELECT provider_order FROM checkout_bindings WHERE ref=s.ref) provider_order,
        (SELECT stage FROM shipments WHERE ref=s.ref) stage,
        (SELECT reason FROM refund_requests WHERE ref=s.ref) refund_reason,
        (SELECT id FROM hosted_attempts WHERE ref=s.ref ORDER BY created DESC LIMIT 1) last_failed_id
        FROM hosted_sales s JOIN users u ON s.uid=u.id ORDER BY s.created DESC""")
    sales=[]
    for r in data:
        address=r.pop('address')
        if not (start<=(r['paid_at'] or r['created'])[:10]<=end and q in ' '.join(map(str,r.values())).lower()):continue
        r['physical']=bool(address)
        sales.append(r)
    if request.args.get('export')=='csv':
        audit('Export hosted sales')
        out=io.StringIO()
        writer=csv.writer(out)
        cols=['ref','product','title','uid','name','mobile','amount','state','payment','method','created','paid_at','refunded','fee','tax','last_failed_id','provider_order','stage']
        writer.writerow([k+'_paise' if k in ('amount','fee','tax','refunded') else k for k in cols])
        for sale in sales:
            line=[str(sale[k]) if sale[k]!=None else '' for k in cols]
            writer.writerow(["'"+s if s.lstrip().startswith(('=','+','-','@')) else s for s in line])
        return Response(out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=Growth-sales.csv'})
    paid=[r for r in sales if r['payment']]
    totals=dict(verified=len(paid),gross=sum(r['amount'] for r in paid),today=sum(r['amount'] for r in paid if (r['paid_at'] or '')[:10]==now()[:10]),refunds=sum(r['refunded'] for r in paid))
    return render_template('sales.html',sales=sales,totals=totals,preview_guide=listing(GUIDE,preview=True) if not opened() and g.user['role']=='owner' else {},can_check=credentials(),can_pay=opened(),batches=rows('SELECT * FROM merchant_batches ORDER BY processed DESC'),
        exceptions=rows("SELECT * FROM guide_events WHERE outcome='review' ORDER BY created DESC LIMIT 100"))

