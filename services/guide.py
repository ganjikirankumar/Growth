from pathlib import Path
import hashlib,io,os,base64
from flask import send_file
from models import app,ROOT,abort,insert,new,now,one,run,val,require

GUIDE='GDG01'
TITLE='Growth Digital Gardening Guide'
PRICE=19900
DIGEST='6c2e254c78bb57f7a6e3ebcfbb1c2b0697435a0e7d807341428312f56a6b8e6a'
REFUND='Refunds are available for duplicate payments, failed delivery or defective files. Open a support ticket with your order ID. Applicable consumer rights are unaffected.'

def guide_bytes():
    if not app.config["LIVE"] and not app.testing and not app.config['PRODUCTION']:return None
    try:data=base64.b64decode(os.getenv('GUIDE_PDF_BASE64',''),validate=True)
    except ValueError:return None
    if hashlib.sha256(data).hexdigest()==DIGEST:return data
    for path in (Path('/etc/secrets/growth-guide.pdf'),ROOT/'instance'/'growth-guide.pdf'):
        try:data=path.read_bytes()
        except OSError:continue
        if hashlib.sha256(data).hexdigest()==DIGEST:return data
    return None

def stage_guide():
    require(guide_bytes(),'Install the reviewed PDF privately before staging.')
    if one('SELECT id FROM products WHERE id=?',GUIDE):return False
    run('INSERT INTO product_categories(name) VALUES (?) ON CONFLICT DO NOTHING','Digital guides')
    insert('products',id=GUIDE,name=TITLE,category='Digital guides',price=PRICE,mrp=PRICE,
           spec='English PDF • 10 pages',stock=100000,rate=0,published=0,created=now(),
           description='Grow amaranth, coriander and chillies at home. Includes seed selection, organic growing methods, plant care and a printable log. '+REFUND,
           delivery='Download from your dashboard within 5 minutes of verified payment.')
    insert('product_images',id=new(),product=GUIDE,url='/static/images/guide-cover.webp')
    return True

def entitled(user):
    from services.hosted import owned
    if owned(user):return True
    if not app.testing and not app.config['LIVE']:return False
    return bool(val("""SELECT count(*) FROM orders o
        JOIN order_items i ON i.order_id=o.id
        JOIN payment_transactions t ON t.order_id=o.id AND t.uid=o.uid
        WHERE o.uid=? AND i.product=? AND o.method='Razorpay'
        AND t.status='Successful' AND t.payment IS NOT NULL
        AND t.amount=o.amount AND o.status IN ('Payment confirmed','Delivered')""",user,GUIDE))

def download(user):
    if not entitled(user):abort(404)
    from services.hosted import asset_bytes
    asset=val("SELECT asset FROM hosted_sales WHERE uid=? AND product=? AND state='paid'",user,GUIDE)
    data=asset_bytes(asset) if asset else guide_bytes()
    require(data,'Download unavailable. Contact support with your order ID for delivery or a refund.')
    return send_file(io.BytesIO(data),mimetype='application/pdf',as_attachment=True,
                     download_name='Growth-Digital-Gardening-Guide.pdf',conditional=False)
