import os
import json,sqlite3,collections
DB='file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro'
c=sqlite3.connect(DB,uri=True)
P=json.load(open('prices.json'))
by=collections.defaultdict(list)
for x in P:
    if x['advisor_id'] and x['parsed']: by[(x['advisor_id'],x['code'])].append(x)
comp={r[0]:(r[1],r[2],r[3]) for r in c.execute('select company_id,bookings_per_month,annual_revenue_eur,employees from companies')}
def price(x,cid):
    p=x['parsed']; f=1.19 if x['incl_vat'] else 1.0
    if p['type']=='flat': return [round(p['price']/f,2)]
    if p['type']=='on_request': return ['on_request']
    out=[]
    for lim,pr in p['tiers']: out.append('on_request' if pr is None else round(pr/f,2))
    return out   # any tier counts as candidate; exact tier checked separately
def tier_exact(x,cid,code):
    p=x['parsed']; f=1.19 if x['incl_vat'] else 1.0
    if p['type']!='tiers': return None
    v=comp[cid][0] if code=='S07' else comp[cid][1]
    for lim,pr in p['tiers']:
        if lim is None or v<=lim: return 'on_request' if pr is None else round(pr/f,2)
    return None
items=list(c.execute("""select i.advisor_id,it.service_code,it.unit_price_eur,i.period,i.issue_date,i.company_id,it.quantity,it.description
  from invoices i join invoice_items it using(invoice_id) where i.issuer='advisor'"""))
st=collections.Counter(); bycode=collections.defaultdict(collections.Counter); ex=collections.defaultdict(list)
for a,code,up,period,issue,cid,qty,desc in items:
    docs=by.get((a,code))
    if not docs: st['no_pdf_price']+=1; bycode[code]['no_pdf_price']+=1; continue
    ref=issue
    valid=[d for d in docs if d['valid_from'] and d['valid_from']<=ref]
    latest=max((d['valid_from'] for d in valid),default=None)
    cur=[d for d in valid if d['valid_from']==latest]
    allc=set(v for d in docs for v in price(d,cid))
    curc=set(v for d in cur for v in price(d,cid))
    curx=set(v for d in cur for v in ([tier_exact(d,cid,code)] if d['parsed']['type']=='tiers' else price(d,cid)))
    if up in curx: k='match_current_list'
    elif up in curc: k='match_current_other_tier'
    elif up in allc: k='match_older_or_newer_list'
    elif 'on_request' in curx: k='pdf_says_on_request'
    else: k='mismatch'
    st[k]+=1; bycode[code][k]+=1
    if k in('mismatch','match_older_or_newer_list') and len(ex[k])<12: ex[k].append((a,code,up,period,issue,sorted((d['valid_from'] or '',d['file'],str(price(d,cid))) for d in docs)))
n=sum(st.values()); print('advisor invoice lines',n)
for k,v in st.most_common(): print(f'  {k:28s}{v:6d} {v/n:6.1%}')
for code in sorted(bycode): print(code,dict(bycode[code]))
for k in ex:
    print('---',k)
    for e in ex[k][:8]: print(e)
json.dump({k:v for k,v in st.items()},open('val.json','w'))
