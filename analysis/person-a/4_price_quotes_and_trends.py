import sqlite3,collections,re,statistics,json,os
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
q=lambda s,*a:list(c.execute(s,a))
cats=json.load(open('cats.json'))
T={t[0]:t for t in q("select ticket_id,company_id,subject,description,status,assigned_agent,first_response_minutes,created_at,resolved_at,satisfaction,julianday(resolved_at)-julianday(created_at) from tickets")}
msgs=collections.defaultdict(list)
for tid,s,a,at,b in q("select ticket_id,sender,author,sent_at,body from ticket_messages order by ticket_id,sent_at"): msgs[tid].append((s,a,at,' '.join(b.split())))
syn={n:code for code,n in q("select distinct service_code,service_name from advisor_contracts union select distinct service_code,service_name from addon_orders")}
names=sorted(syn,key=len,reverse=True)
adv={r[0]:r[1] for r in q("select company_id,advisor_id from companies")}
inv=collections.defaultdict(collections.Counter)
for a,code,up,m in q("select i.advisor_id,it.service_code,it.unit_price_eur,substr(i.issue_date,1,7) from invoices i join invoice_items it using(invoice_id) where issuer='advisor'"): inv[(a,code)][up]+=1
G=collections.defaultdict(list)
for tid,k in cats.items(): G[k].append(tid)
res=collections.Counter(); lab=collections.Counter(); path=collections.defaultdict(list)
for tid in G['price_question']:
    t=T[tid]; ag=[m[3] for m in msgs[tid] if m[0]=='agent']
    if not ag: res['no reply']+=1; continue
    deferred=ag[0].startswith('Thanks for your message. We are checking this with your tax advisor')
    path['deferred to advisor' if deferred else 'answered directly'].append(t)
    if deferred: continue
    svc=next((n for n in names if n in t[3]),None); code=syn.get(svc)
    pm=re.search(r'([\d,]+\.\d{2}) €',ag[0])
    if not pm: res['direct, no price']+=1; continue
    p=float(pm.group(1).replace(',',''))
    lab['says VAT included' if 'VAT included' in ag[0] else 'says net' if 'net' in ag[0] else 'does not say net or gross']+=1
    truth=inv.get((adv.get(t[1]),code))
    if not truth or code not in('S01','S02','S13','S16','S04','S05','S06','S09','S11','S15','S08'): res['direct, no invoice price to compare']+=1; continue
    nets=set(truth)
    if p in nets: res['quoted = invoiced net price']+=1
    elif any(abs(p-round(n*1.19,2))<0.011 for n in nets): res['quoted = invoiced price incl. VAT']+=1
    else: res['quoted price never invoiced by this advisor']+=1
print('price_question',len(G['price_question']))
for k,v in path.items():
    rs=[t[10] for t in v if t[10] is not None]; s=[t[9] for t in v if t[9]]
    print('  ',k,len(v),'median days to resolve',round(statistics.median(rs),1),'sat',round(sum(s)/len(s),2))
print('  direct answers vs invoices:',dict(res)); print('  labels:',dict(lab))
# monthly trend with categories share
print('monthly volume & median first response h & median resolve d:')
for m,n in q("select substr(created_at,1,7),count(*) from tickets group by 1"):
    fr=[t[6]/60 for t in T.values() if t[7][:7]==m and t[6] is not None]; rs=[t[10] for t in T.values() if t[7][:7]==m and t[10] is not None]
    print('  ',m,n,round(statistics.median(fr),1),round(statistics.median(rs),1))
# grouping into owner buckets
own={'price_question':'advisor price','negotiate_price':'advisor price','order_service':'advisor price','invoice_dispute':'advisor invoice','invoice_explain':'advisor invoice','advisor_silent':'advisor service','order_not_delivered':'advisor service','change_advisor':'advisor service','late_penalty':'advisor service','advisor_complaint':'advisor service'}
b=collections.Counter(own.get(k,'klarbuch') for k in cats.values()); print('owner buckets',dict(b),{k:f'{v/len(cats):.1%}' for k,v in b.items()})
# invoice_dispute outcomes
cn=collections.Counter()
for tid in G['invoice_dispute']:
    a=' | '.join(m[3] for m in msgs[tid] if m[0]=='agent')
    cn['customer right (corrected or credited)' if 'You are right' in a else 'invoice correct' if ('invoice is correct' in a or 'nothing to correct' in a or 'as in the price list' in a or 'so the invoice is correct' in a) else 'checking with advisor' if 'checking this with your tax advisor' in a else 'other']+=1
print('invoice_dispute outcomes',dict(cn))
# agent workload sanity
print('tickets/agent',round(len(T)/12),'period days',q("select julianday(max(created_at))-julianday(min(created_at)) from tickets"))
# satisfaction low categories and overall
s=[t[9] for t in T.values() if t[9]]; print('satisfaction avg',round(sum(s)/len(s),2),'share 1-2',round(sum(x<=2 for x in s)/len(s),3),'rated',len(s))
# time-of-first-response vs satisfaction
for lo,hi in [(0,8),(8,24),(24,48),(48,96),(96,1e9)]:
    v=[t[9] for t in T.values() if t[9] and t[6] is not None and lo<=t[6]/60<hi]; print('   first response',lo,'-',hi,'h: n',len(v),'sat',round(sum(v)/len(v),2))
