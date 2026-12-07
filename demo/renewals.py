"""Local projected monthly rollovers; bank confirmation remains necessary."""
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
import calendar, json, os, tempfile, threading

FILE=Path(__file__).resolve().parent/'renewals.json'
LOCK=threading.RLock()
INITIAL=[
 {'id':'JPY-1','currency':'JPY','principal':'1769129','interest':'442','rate':'0.0030'},
 {'id':'JPY-2','currency':'JPY','principal':'235377','interest':'10','rate':'0.0005'},
 {'id':'EUR-1','currency':'EUR','principal':'800','interest':'1.61','rate':'0.0242'},
 {'id':'USD-1','currency':'USD','principal':'519.69','interest':'0.91','rate':'0.0210'},
]
def next_month(d):
    y=d.year+(d.month==12); m=d.month%12+1
    return date(y,m,min(d.day,calendar.monthrange(y,m)[1]))
def today_shanghai(): return datetime.now(ZoneInfo('Asia/Shanghai')).date()
def create_initial():
    return {'version':1,'accounts':[{'id':x['id'],'currency':x['currency'],'periods':[{'start':None,'due':'2026-12-19','principal':x['principal'],'interest':x['interest'],'rate':x['rate'],'status':'用户提供','basis':'用户提供的预计利息'}]} for x in INITIAL]}
def refresh(as_of=None):
    as_of=as_of or today_shanghai()
    with LOCK:
        state=json.loads(FILE.read_text(encoding='utf-8')) if FILE.exists() else create_initial()
        changed=not FILE.exists()
        for account in state['accounts']:
            while date.fromisoformat(account['periods'][-1]['due']) <= as_of:
                prev=account['periods'][-1]; start=date.fromisoformat(prev['due']); due=next_month(start)
                principal=Decimal(prev['principal'])+Decimal(prev['interest']); rate=Decimal(prev['rate'])
                # Indicative actual/365, not the bank's credited amount.
                interest=(principal*rate*Decimal((due-start).days)/Decimal(365)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
                account['periods'].append({'start':start.isoformat(),'due':due.isoformat(),'principal':str(principal),'interest':str(interest),'rate':str(rate),'status':'估算待核对','basis':'沿用上期利率，按实际天数/365估算，银行实际计息可能不同'})
                changed=True
        if changed:
            fd,tmp=tempfile.mkstemp(dir=FILE.parent,prefix='.renewals-')
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(state,f,ensure_ascii=False,indent=2)
                os.replace(tmp,FILE)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
        return state
