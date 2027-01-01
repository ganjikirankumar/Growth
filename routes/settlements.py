from flask import Blueprint
from models import *
from services import payments

reports=Blueprint('reports',__name__)

def import_day(day,offset):
    result=payments.api(f'settlements/recon/combined?year={day.year}&month={day.month:02}&day={day.day:02}&count=100&skip={offset}')
    require(isinstance(result.get('items'),list),'Invalid gateway report.')
    count=0
    for item in result['items']:
        kind=item.get('type')
        if kind not in ('payment','refund') or item.get('currency')!='INR':continue
        entity=item['entity_id']
        pid=entity if kind=='payment' else item.get('payment_id')
        t=one("SELECT * FROM payment_transactions WHERE payment=? AND status IN ('Successful','Refunded')",pid)
        if not t:continue
        amounts=[item[k] for k in ('amount','fee','tax','credit','debit')]
        require(all(type(n)==int and n>=0 for n in amounts) and (item['amount']==t['amount'] if kind=='payment' else item['amount']<=t['amount']),'Check gateway amounts.')
        settled=bool(item.get('settled') and item.get('settlement_id') and item.get('settled_at'))
        stamp=datetime.fromtimestamp(item['settled_at'],IST).isoformat() if settled else None
        status='Processed' if settled else ('On hold' if item.get('on_hold') else 'Pending')
        run("""INSERT INTO settlements VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(entity) DO UPDATE SET fee=excluded.fee,tax=excluded.tax,net=excluded.net,
          status=excluded.status,settled_at=excluded.settled_at,batch=excluded.batch,utr=excluded.utr,created=excluded.created
          WHERE settlements.tx=excluded.tx""",entity,t['id'],kind,*amounts[:3],item['credit']-item['debit'],
          status,stamp,item.get('settlement_id'),item.get('settlement_utr'),now())
        count+=1
    audit(f'Settlement recon {day} offset {offset} matched {count}')
    return count,len(result['items'])==100

@reports.route('/admin/settlements',methods=['GET','POST'])
@allowed('finance','owner')
def settlements():
    if request.method=='POST':
        try:day=datetime.strptime(field('day'),'%Y-%m-%d').date()
        except ValueError:raise Problem('Choose a valid date.')
        offset=number('offset',0,10000000)
        count,more=import_day(day,offset)
        path='/admin/settlements?day='+day.isoformat()
        if more:path+='&offset='+str(offset+100)
        return go(path,f'{count} matching entries refreshed.'+(' Import the next page to continue.' if more else ''))
    data=rows("""SELECT t.id,t.order_id,t.payment,t.amount gross,t.status payment_status,s.*,
        coalesce(s.status,'Unreconciled') state FROM payment_transactions t LEFT JOIN settlements s ON s.tx=t.id
        WHERE t.status IN ('Successful','Refunded') ORDER BY t.created DESC""")
    gross=one("""SELECT count(*) n,coalesce(sum(amount),0) gross,
        coalesce(sum(CASE WHEN status='Refunded' THEN amount ELSE 0 END),0) refunded
        FROM payment_transactions WHERE status IN ('Successful','Refunded')""")
    totals=one("""SELECT coalesce(sum(fee),0) fees,coalesce(sum(tax),0) taxes,
        coalesce(sum(CASE WHEN status='Processed' THEN net ELSE 0 END),0) net,
        coalesce(sum(CASE WHEN kind='refund' THEN -net ELSE 0 END),0) deductions,
        count(DISTINCT CASE WHEN status='Processed' THEN batch END) batches FROM settlements""")
    totals['pending']=val("""SELECT count(*) FROM payment_transactions t WHERE status IN ('Successful','Refunded')
        AND NOT EXISTS (SELECT 1 FROM settlements s WHERE s.tx=t.id AND s.kind='payment' AND s.status='Processed')""")
    return render_template('settlements.html',data=data,totals=totals,gross=gross,today=now()[:10])
