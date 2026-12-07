from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.request import Request, urlopen
from pathlib import Path
from datetime import datetime
import json, re, os, tempfile, math
from urllib.parse import urlparse
import renewals
import threading, time
import markdown
import bleach

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
SYMBOLS = ['hk03690','sh600036','sh600900','hk00941','sh601088','sz002594','hk09992','sz000333','sh512890']
FILES = {'hk03690':'美团持仓策略.md','sh600036':'招商银行持仓策略.md','sh600900':'长江电力持仓策略.md','hk00941':'中国移动持仓策略.md','sh601088':'中国神华持仓策略.md','sz002594':'比亚迪持仓策略.md','hk09992':'泡泡玛特持仓策略.md','sz000333':'美的集团.md'}
CACHE = BASE / 'quotes-cache.json'
FX_CACHE = BASE / 'fx-cache.json'
STATE = BASE / 'portfolio.json'
INITIAL = {'cash':39500, 'fx':None, 'positions':[{'id':'sz002594','shares':200,'cost':76.775},{'id':'sh600036','shares':500,'cost':-18.753},{'id':'sh600900','shares':700,'cost':12.25},{'id':'sh512890','shares':100,'cost':1.25},{'id':'hk03690','shares':1600,'cost':60.194},{'id':'hk09992','shares':200,'cost':109.908}], 'transactions':[]}
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(BASE),**kwargs)
    def do_GET(self):
        if self.path == '/api/renewals':
            self.send_json(renewals.refresh()); return
        if self.path == '/api/portfolio':
            self.send_json(json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else INITIAL); return
        if self.path == '/api/master-strategy':
            text=(ROOT/'最终投资策略.md').read_text(encoding='utf-8')
            rendered=markdown.markdown(text, extensions=['tables','sane_lists'])
            safe=bleach.clean(rendered,tags=['p','br','strong','em','h1','h2','h3','h4','ul','ol','li','blockquote','code','pre','table','thead','tbody','tr','th','td','hr'],attributes={},strip=True)
            self.send_json({'html':safe}); return
        if self.path == '/api/fx':
            try:
                req=Request('https://api.frankfurter.dev/v1/latest?base=CNY&symbols=AUD,JPY,EUR,USD,HKD',headers={'User-Agent':'SalaryGo/1.0'})
                with urlopen(req,timeout=12) as response: remote=json.loads(response.read())
                raw=remote['rates']; required=('AUD','JPY','EUR','USD','HKD')
                rates={k:1/float(raw[k]) for k in required}
                if any(not math.isfinite(v) or v<=0 for v in rates.values()): raise ValueError('汇率无效')
                data={'rates':rates,'date':remote['date'],'fetchedAt':datetime.now().astimezone().isoformat(),'source':'Frankfurter 参考汇率','cached':False}
                FX_CACHE.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
            except Exception:
                if FX_CACHE.exists():
                    data=json.loads(FX_CACHE.read_text(encoding='utf-8')); data['cached']=True
                else: data={'rates':{},'cached':True,'error':'汇率暂不可用'}
            self.send_json(data); return
        if self.path == '/api/quotes':
            try:
                req=Request('https://qt.gtimg.cn/q='+','.join(SYMBOLS), headers={'User-Agent':'Mozilla/5.0','Referer':'https://gu.qq.com/'})
                with urlopen(req,timeout=12) as response: raw=response.read().decode('gb18030',errors='replace')
                quotes={}
                for symbol, body in re.findall(r'v_(\w+)="([^"]*)"',raw):
                    parts=body.split('~')
                    if symbol not in SYMBOLS or len(parts)<34: continue
                    try:
                        price=float(parts[3]); previous=float(parts[4]); change=float(parts[32])
                        if price<=0: continue
                        quotes[symbol]={'price':price,'previous':previous,'change':change,'time':parts[30]}
                    except (ValueError,IndexError): continue
                if not quotes: raise ValueError('接口未返回有效行情')
                data={'quotes':quotes,'fetchedAt':datetime.now().astimezone().isoformat(),'source':'腾讯行情接口','cached':False}
                CACHE.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
            except Exception as e:
                if CACHE.exists():
                    data=json.loads(CACHE.read_text(encoding='utf-8')); data.update(cached=True,error=str(e))
                else: data={'quotes':{},'cached':True,'error':str(e)}
            self.send_json(data); return
        if self.path.startswith('/api/strategy?symbol='):
            symbol=self.path.split('=',1)[1]; name=FILES.get(symbol)
            if not name: self.send_error(404); return
            text=(ROOT/'持仓策略'/name).read_text(encoding='utf-8')
            rendered=markdown.markdown(text, extensions=['tables', 'sane_lists'])
            safe=bleach.clean(rendered, tags=['p','br','strong','em','h1','h2','h3','h4','h5','h6','ul','ol','li','blockquote','code','pre','table','thead','tbody','tr','th','td','hr','del'], attributes={}, strip=True)
            self.send_json({'html':safe,'file':name}); return
        if self.path.startswith('/api/cached'):
            self.send_json(json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.exists() else {'quotes':{}}); return
        if self.path != '/' and self.path not in ['/index.html','/app.js','/style.css']:
            self.send_error(404); return
        super().do_GET()
    def do_POST(self):
        if self.path != '/api/portfolio': self.send_error(404); return
        origin=self.headers.get('Origin','')
        parsed=urlparse(origin)
        if parsed.scheme!='http' or parsed.netloc!='127.0.0.1:8765' or self.headers.get('Content-Type','').split(';')[0]!='application/json':
            self.send_error(403); return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<=0 or length>200000: raise ValueError('数据大小无效')
            obj=json.loads(self.rfile.read(length))
            if not isinstance(obj,dict) or not isinstance(obj.get('positions'),list) or not isinstance(obj.get('transactions'),list): raise ValueError('数据格式无效')
            if len(obj['positions'])>len(SYMBOLS) or len(obj['transactions'])>1000: raise ValueError('数据过多')
            ids=set()
            for p in obj['positions']:
                if p.get('id') not in SYMBOLS or p['id'] in ids: raise ValueError('股票代码无效')
                ids.add(p['id'])
                if not isinstance(p.get('shares'),int) or isinstance(p['shares'],bool) or p['shares']<0 or p['shares']>100000000: raise ValueError('持仓数量无效')
                if p.get('cost') is not None and (not isinstance(p['cost'],(int,float)) or isinstance(p['cost'],bool) or not math.isfinite(p['cost'])): raise ValueError('成本无效')
            for k in ('cash','fx'):
                v=obj.get(k)
                if v is not None and (not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) or v<0 or (k=='fx' and v==0)): raise ValueError('资金或汇率无效')
            fd,tmp=tempfile.mkstemp(dir=BASE,prefix='.portfolio-')
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
                os.replace(tmp,STATE)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
            self.send_json({'ok':True})
        except (ValueError,TypeError,KeyError,json.JSONDecodeError) as e:
            self.send_error(400,str(e))
    def send_json(self,data):
        encoded=json.dumps(data,ensure_ascii=False).encode(); self.send_response(200); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(encoded)
def renewal_worker():
    while True:
        try: renewals.refresh()
        except Exception as e: print('续存检查失败:', e, flush=True)
        time.sleep(3600)
if __name__=='__main__':
    threading.Thread(target=renewal_worker,daemon=True).start()
    os.chdir(BASE); print('投资看板：http://127.0.0.1:8765',flush=True); ThreadingHTTPServer(('127.0.0.1',8765),Handler).serve_forever()
