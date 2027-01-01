import json,os
from urllib.request import Request,urlopen

def send_email(recipient,subject,body):
    payload={"from":os.environ['SMTP_FROM'],"to":[recipient],"subject":subject,"text":body}
    req=Request('https://api.resend.com/emails',data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+os.environ['RESEND_API_KEY'],'Content-Type':'application/json','User-Agent':'Growth/1.0'})
    with urlopen(req,timeout=8) as response:
        if not json.load(response).get('id'):raise ValueError('Delivery not accepted')
