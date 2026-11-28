import os
import json,re,sqlite3,collections,unicodedata
DB='file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro'
c=sqlite3.connect(DB,uri=True)
rows=json.load(open('inv3.json'))
adv=[dict(zip(['id','name','firm','city','email','phone'],r)) for r in c.execute('select advisor_id,name,firm,city,email,phone from advisors')]
def norm(s): return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',s.lower()).encode('ascii','ignore').decode())
# --- advisor identity: name+email, else name+city, else phone
for r in rows:
    t=r['text']; nt=norm(t[:500]); r['advisor_id']=None; r['match_how']=None
    cands=[a for a in adv if a['email'] in t and a['name'] in t]
    how='name+email'
    if len(cands)!=1:
        cands=[a for a in adv if norm(a['name']) in nt and norm(a['city']) in nt]; how='name+city(fuzzy)'
    if len(cands)!=1:
        cands=[a for a in adv if norm(a['phone']) in nt]; how='phone'
    if len(cands)==1: r['advisor_id']=cands[0]['id']; r['match_how']=how
# --- synonym map from DB
syn={}
for code,name in c.execute("select distinct service_code,service_name from advisor_contracts union select distinct service_code,service_name from addon_orders"):
    syn[name]=code
names=sorted(syn,key=len,reverse=True)
pat=re.compile('|'.join(re.escape(n).replace(r'\ ',r'\s+') for n in names))
PRICE=r'(\d{1,3}(?:,\d{3})*\.\d{2})\s*€'
def parse_window(w):
    w=re.sub(r'\s+',' ',w)
    tiers=re.findall(r'(?:up to\s*(€?[\d,]+)[^:]{0,30}|above):\s*(?:'+PRICE+'|(on request))',w)
    if tiers and 'up to' in w:
        out=[]
        for m in re.finditer(r'(up to\s*€?\s*([\d,]+)[^:]{0,30}|above):\s*(?:'+PRICE+'|(on request))',w):
            lim=float(m.group(2).replace(',','')) if m.group(2) else None
            pr=float(m.group(3).replace(',','')) if m.group(3) else None
            out.append([lim,pr])
        return {'type':'tiers','tiers':out}
    m=re.search(PRICE+'|(on request)',w)
    if not m: return None
    if m.group(2): return {'type':'on_request'}
    return {'type':'flat','price':float(m.group(1).replace(',',''))}
res=[]
for r in rows:
    if r['newsletter']: continue
    t=r['text']
    if r['terms']:
        # keep only pages that are not terms / statutory tables: those containing a known service name
        t='\f'.join(p for p in t.split('\f') if pat.search(p) and 'General terms' not in p[:400] and p.count('up to')<25)
    incl = 'incl. 19' in r['text']
    ms=list(pat.finditer(t))
    seen=set()
    for i,m in enumerate(ms):
        name=re.sub(r'\s+',' ',m.group(0)); code=syn[name]
        end=ms[i+1].start() if i+1<len(ms) else min(len(t),m.end()+400)
        p=parse_window(t[m.end():end][:500])
        if code in seen or p is None: continue
        seen.add(code)
        res.append(dict(file=r['file'],advisor_id=r['advisor_id'],valid_from=(r['valid_from'] or [None])[0],ocr=r['ocr'],layout=r['layout'],incl_vat=incl,code=code,name=name,parsed=p))
json.dump(rows,open('inv4.json','w')); json.dump(res,open('prices.json','w'))
print('identity:',collections.Counter(r['match_how'] for r in rows))
print('unmatched files:',[r['file'] for r in rows if not r['advisor_id']])
print('price rows',len(res),'by type',collections.Counter((x['parsed'] or {}).get('type') for x in res))
print('incl VAT docs',sum(1 for r in rows if 'incl. 19' in r['text']),' plus VAT docs',sum(1 for r in rows if 'plus 19' in r['text']))
docs=[r for r in rows if not r['newsletter']]
have=collections.Counter(x['file'] for x in res)
print('price docs',len(docs),'docs with 0 services found',[r['file'] for r in docs if have[r['file']]==0])
print('services per doc',collections.Counter(have[r['file']] for r in docs))
print('none-parsed by layout/ocr',collections.Counter((x['layout'],x['ocr']) for x in res if not x['parsed']), 'total by layout',collections.Counter((x['layout'],x['ocr']) for x in res))
