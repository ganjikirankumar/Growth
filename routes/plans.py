from flask import Blueprint
from models import *
from services.simulation import sweep,installment

plans=Blueprint('plans',__name__)

@plans.before_request
def sandbox():
    if app.config['LIVE']:abort(404)

def catalog():
    return rows("""SELECT p.*,(SELECT count(*) FROM activations WHERE plan=p.id) participants,
        (SELECT count(*) FROM activations WHERE plan=p.id AND status='Active') running
        FROM plans p ORDER BY position,name""")

@plans.get('/plans')
def listing():
    return render_template('plans.html',items=[p for p in catalog() if p['status']=='Published'],mode='list',nonce=new())

@plans.post('/plans')
@allowed('member')
def activate():
    require(request.form.get('terms'),'Accept the simulation terms.')
    sweep(uid())
    p=one("SELECT * FROM plans WHERE id=? AND status='Published'"+lock(),field('id'))
    require(p and p['revision']==field('revision'),'Plan changed. Review the latest terms.')
    token=field('nonce',32)
    require(re.fullmatch('[A-F0-9]{16}',token),'Refresh the plans page.')
    nonce=uid()+p['id']+token
    if one('SELECT id FROM activations WHERE nonce=?',nonce):return redirect('/my-plans')
    count=val("SELECT count(*) FROM activations WHERE uid=? AND plan=? AND status NOT IN ('Rejected','Expired') AND (started IS NOT NULL OR status<>'Cancelled')",uid(),p['id'])
    require(count<p['cap'],'Activation limit reached.')
    aid=new('A')
    insert('activations',id=aid,uid=uid(),plan=p['id'],snapshot=json.dumps(p),created=now(),nonce=nonce,status='Pending')
    audit('Simulation requested '+aid)
    return go('/my-plans','Request submitted for review. No money was charged.')

def history(admin=False):
    sweep(None if admin else uid())
    clause,args=('',()) if admin else (' WHERE uid=?',(uid(),))
    records=rows('SELECT * FROM activations'+clause+' ORDER BY created DESC',*args)
    index={}
    for a in records:
        a.update(p=json.loads(a['snapshot']),credits=[],credited=0)
        index[a['id']]=a
    for c in rows('SELECT c.* FROM simulated_credits c JOIN activations a ON a.id=c.activation'+clause+' ORDER BY due DESC',*args):
        a=index.get(c['activation'])
        if a:
            a['credits'].append(c)
            a['credited']+=c['amount']
    for a in records:
        a['remaining']=a['p']['total']-a['credited'] if a['status']=='Active' else 0
    return records

@plans.route('/my-plans',methods=['GET','POST'])
@allowed()
def mine():
    if request.method=='POST':
        aid=field('id')
        require(run("UPDATE activations SET status='Cancelled' WHERE id=? AND uid=? AND status='Pending'",aid,uid()).rowcount,'Request already reviewed.')
        audit('Cancelled request '+aid)
        return go('/my-plans','Request cancelled.')
    return render_template('plans.html',mode='mine',records=history(),section='my-plans')

@plans.route('/admin/plans',methods=['GET','POST'])
@allowed('owner')
def manage():
    if request.method=='GET':
        items=catalog()
        edit=one('SELECT * FROM plans WHERE id=?',request.args.get('edit',''))
        return render_template('plans.html',mode='manage',items=items,edit=edit)
    action=field('action')
    pid=field('id',32,True)
    old=one('SELECT * FROM plans WHERE id=?'+lock(),pid)
    require(not pid or old,'Unknown plan.')
    if action=='save':
        days=number('days',1,3650)
        amount=number('amount',100,10000000000,100)
        total=number('total',1,10000000000,100)
        dist=field('distribution')
        require(dist in ('Daily','Completion'),'Invalid distribution.')
        image=upload(request.files['image']) if request.files.get('image') else old.get('image','/static/images/farm.webp')
        daily=installment(total,days) if dist=='Daily' else 0
        if dist=='Daily' and field('installment',16,True):
            daily=number('installment',1,total,100)
            require(days>1 and daily*(days-1)<total,'Daily amounts must leave a positive final installment.')
        data=dict(name=field('name',80),image=image,amount=amount,total=total,days=days,
            daily=daily,distribution=dist,
            cap=number('cap',1,1000),position=number('position'),revision=new())
        if old:
            require(old['revision']==field('revision'),'Refresh before editing.')
            run('UPDATE plans SET '+','.join(k+'=?' for k in data)+' WHERE id=?',*data.values(),pid)
        else:
            pid=new('P')
            insert('plans',id=pid,created=now(),status='Draft',**data)
    elif action=='Duplicate' and old:
        old.update(id=new('P'),name=(old['name'][:73]+' (copy)'),revision=new(),status='Draft',created=now())
        insert('plans',**old)
    elif action=='Delete':
        require(run("DELETE FROM plans WHERE id=? AND status='Draft' AND NOT EXISTS(SELECT 1 FROM activations WHERE plan=?)",pid,pid).rowcount,'Only unused drafts can be deleted.')
    else:
        require(old and action in ('Published','Disabled','Archived'),'Invalid action.')
        run('UPDATE plans SET status=?,revision=? WHERE id=?',action,new(),pid)
    audit('Simulation plan '+pid+' '+action)
    return go('/admin/plans','Plan updated. Existing requests retain their original terms.')

@plans.route('/admin/activations',methods=['GET','POST'])
@allowed('owner','manager')
def reviews():
    if request.method=='GET':
        records=history(True)
        if request.args.get('plan'):records=[a for a in records if a['plan']==request.args['plan']]
        return render_template('plans.html',mode='review',records=records)
    sweep()
    a=one('SELECT * FROM activations WHERE id=?'+lock(),field('id'))
    action=field('action')
    require(a and a['uid']!=uid() and action in {'Pending':['Approve','Reject'],'Active':['Cancel']}.get(a['status'],[]),'Invalid review.')
    stamp=datetime.now(IST)
    if action=='Approve':
        require(val('SELECT status FROM users WHERE id=?',a['uid'])=='active','Member is suspended.')
        end=stamp+timedelta(days=json.loads(a['snapshot'])['days'])
        run("UPDATE activations SET status='Active',started=?,ends=?,reviewer=?,reviewed=? WHERE id=?",stamp.isoformat(),end.isoformat(),uid(),now(),a['id'])
    else:
        run("UPDATE activations SET status=?,reason=?,reviewer=?,reviewed=? WHERE id=?",'Rejected' if action=='Reject' else 'Cancelled',field('reason',250),uid(),now(),a['id'])
    audit(action+' simulation '+a['id'])
    notify(a['uid'],'Simulation '+a['id']+' '+{'Approve':'approved','Reject':'rejected','Cancel':'cancelled'}[action])
    return go('/admin/activations','Decision recorded.')
