"""Only this ledger stores simulation credits. No payment or wallet API calls."""
from models import *
from decimal import ROUND_HALF_UP
import threading

def installment(total,days):
    daily=int((Decimal(total)/days).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    if daily*(days-1)>=total:daily=total//days
    require(daily>0,'The projection must allow at least one paise per day.')
    return daily

def sweep(user=None,clock=None):
    if app.config['LIVE'] or settings().get('environment')=='live':return
    stamp=clock or datetime.now(IST)
    where=' AND uid=?' if user else ''
    args=(user,) if user else ()
    records=rows("""SELECT * FROM activations WHERE
        ((status='Pending' AND created<=?) OR (status='Active' AND started<=?))"""+where+' ORDER BY id'+lock(),
        (stamp-timedelta(days=7)).isoformat(),(stamp-timedelta(days=1)).isoformat(),*args)
    for a in records:
        if a['status']=='Pending':
            if datetime.fromisoformat(a['created'])+timedelta(days=7)<=stamp:
                run("UPDATE activations SET status='Expired' WHERE id=?",a['id'])
            continue
        p=json.loads(a['snapshot'])
        start=datetime.fromisoformat(a['started'])
        elapsed=min(p['days'],(stamp-start).days)
        if elapsed<=a['processed']:continue
        for day in range(a['processed']+1,elapsed+1):
            if p['distribution']=='Completion' and day<p['days']:continue
            n=p['daily'] if day<p['days'] else p['total']-p['daily']*(day-1)
            due=(start+timedelta(days=day)).isoformat()
            run("INSERT INTO simulated_credits VALUES(?,?,?,?,?,?) ON CONFLICT(activation,day) DO NOTHING",
                new('S'),a['id'],day,due,n,stamp.isoformat())
        run('UPDATE activations SET processed=?,status=? WHERE id=?',elapsed,'Completed' if elapsed==p['days'] else 'Active',a['id'])

def balances(user):
    return one("""SELECT coalesce(sum(c.amount),0) simulated,
        coalesce(sum(CASE WHEN substr(c.due,1,10)=? THEN c.amount ELSE 0 END),0) simulated_today
        FROM simulated_credits c JOIN activations a ON c.activation=a.id WHERE a.uid=?""",now()[:10],user)

def install(site):
    def tick():
        with site.app_context():
            sweep()
            db().commit()
    site.cli.command('credit-plans')(tick)
    from services import payouts
    @site.cli.command('process-payouts')
    def process_payouts():
        payouts.process()
    if site.testing or not site.config['PRODUCTION']:return
    def worker():
        while True:
            try:
                if not site.config['LIVE']:tick()
                with site.app_context():payouts.process()
            except Exception:site.logger.exception('Background update deferred')
            try:
                from services.recharge import reconcile_pending
                with site.app_context():reconcile_pending()
            except Exception:site.logger.warning('Recharge check deferred')
            threading.Event().wait(300)
    gate=threading.Lock()
    @site.before_request
    def start_worker():
        with gate:
            if 'simulation' not in site.extensions:
                thread=threading.Thread(target=worker,daemon=True)
                thread.start()
                site.extensions['simulation']=thread
