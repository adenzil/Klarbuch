import sqlite3,collections,re,statistics,json,os
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
q=lambda s,*a:list(c.execute(s,a))
cats=json.load(open('cats.json'))
T={t[0]:t for t in q("select ticket_id,company_id,subject,description,status,assigned_agent,first_response_minutes,created_at,resolved_at,satisfaction,requester_email from tickets")}
msgs=collections.defaultdict(list)
for tid,s,a,at,b in q("select ticket_id,sender,author,sent_at,body from ticket_messages order by ticket_id,sent_at"): msgs[tid].append((s,a,at,' '.join(b.split())))
first=lambda tid: next((m[3] for m in msgs[tid] if m[0]=='agent'),None)
G=collections.defaultdict(list)
for tid,k in cats.items(): G[k].append(tid)
plan={r[0]:(r[1],r[2]) for r in q("select s.company_id,p.name,p.max_users from subscriptions s join plans p using(plan_id)")}
maxu={r[0]:r[1] for r in q("select name,max_users from plans")}
# 1 users answers
ok=bad=0; ex=collections.Counter()
for tid in G['plan_question']:
    r=first(tid) or ''
    m=re.match(r'(Start|Business|Pro) includes up to (\d+) users',r)
    if m:
        if int(m.group(2))==maxu[m.group(1)]: ok+=1
        else: bad+=1; ex[(m.group(1),int(m.group(2)))]+=1
print('1 user-limit answers: correct',ok,'wrong',bad,dict(ex))
# 2 payroll included claim
pi=sum(1 for tid in G['plan_question'] if 'Payroll is included' in (first(tid) or '')); pq=sum(1 for tid in G['plan_question'] if re.search(r'plan is|Payroll is included',first(tid) or ''))
print('2 plan content answers:',pq,'of which say payroll is included:',pi)
# 3 howto full templates
cn=collections.Counter(first(tid) for tid in G['howto']); print('3 howto answers:'); [print('    ',n,t) for t,n in cn.most_common()]
# 4 invoice_explain wrong issuer
w=0;n=0
for tid in G['invoice_explain']:
    r=first(tid) or ''; inv=re.search(r'(R-ADV-\d+-\d+|KB-\d+-\d+)',T[tid][3])
    if not inv: continue
    n+=1
    if 'issued by Klarbuch' in r and inv.group(1).startswith('R-ADV'): w+=1
print('4 invoice_explain: tickets',n,'answered "issued by Klarbuch" for an advisor invoice',w)
# 5 reminder truth
paid={r[0] for r in q("select invoice_id from payments where status='succeeded'")}
res=collections.Counter()
for tid in G['reminder_but_paid']:
    r=first(tid) or ''; inv=re.search(r'(R-ADV-\d+-\d+|KB-\d+-\d+)',T[tid][3])
    truth='paid' if inv and inv.group(1) in paid else 'unpaid'
    said='paid' if 'ignore' in r else 'open' if 'still open' in r else 'other'
    res[(truth,said)]+=1
print('5 reminder (truth in payments table, agent said):',dict(res))
# 6 double charge truth
dup={r[0]:r[1] for r in q("select invoice_id,count(*) from payments where status='succeeded' group by 1 having count(*)>1")}
print('6 invoices with 2+ succeeded payments:',len(dup),'| refunds rows',q("select count(*),count(distinct ticket_id),sum(processed_at is null) from refunds"))
res=collections.Counter(); 
reft=collections.defaultdict(list)
for r in q("select ticket_id,processed_at,requested_at,julianday(processed_at)-julianday(requested_at) from refunds"): reft[r[0]].append(r)
for tid in G['double_charge']:
    r=first(tid) or 'none'; inv=re.search(r'(R-ADV-\d+-\d+|KB-\d+-\d+)',T[tid][3])
    said='confirmed' if ('duplicate' in r and 'cannot' not in r) else 'denied' if 'cannot see' in r else 'none'
    truth=('dup' if inv.group(1) in dup else 'nodup') if inv else 'noinv'
    res[(truth,said,'refund_row' if tid in reft else 'no_refund_row')]+=1
print('  double_charge (truth, agent said, refund recorded):',dict(res))
pr=[r[3] for rs in reft.values() for r in rs if r[3] is not None]; print('  refund processing days median',round(statistics.median(pr),1),'unprocessed',sum(1 for rs in reft.values() for r in rs if r[1] is None))
# 7 phrases admitting earlier error
allag=[(tid,m[3]) for tid,ms in msgs.items() for m in ms if m[0]=='agent']
print('7 agent replies saying earlier answer/colleague was wrong:',sum(1 for t,b in allag if 'earlier answer was wrong' in b or 'colleague was wrong' in b),'| "We are checking." only:',sum(1 for t,b in allag if b=='We are checking.'))
# follow-ups caused by earlier support contact
fu=[tid for tid,t in T.items() if re.search(r'your support told me|you promised|your colleague promised|you asked our advisor for us',' '.join(t[3].split()))]
print('  tickets that refer back to an earlier support answer or promise:',len(fu),f'{len(fu)/len(T):.1%}',collections.Counter(cats[t] for t in fu).most_common())
# outcomes of those: support admitted wrong
adm=sum(1 for tid in fu if any(('earlier answer was wrong' in m[3] or 'colleague was wrong' in m[3] or 'never paid out' in m[3] or 'was missing' in m[3]) for m in msgs[tid] if m[0]=='agent'))
print('  of which the agent confirms the earlier answer or handling was wrong:',adm)
# 8 bank details: requester primary?
prim={r[0] for r in q("select email from contacts where is_primary=1")}; allc={r[0] for r in q("select email from contacts")}
res=collections.Counter()
for tid in G['bank_details_change']:
    e=T[tid][10]; res[('primary' if e in prim else 'known_nonprimary' if e in allc else 'unknown_sender', (first(tid) or 'none')[:20])]+=1
print('8 bank details change requests by sender type and reply:',dict(res))
# 9 advisor requests
ar=q("select r.ticket_id,julianday(r.answered_at)-julianday(r.sent_at),r.answered_at is null,r.advisor_id from advisor_requests r")
d=[x[1] for x in ar if x[1] is not None]
print('9 advisor requests',len(ar),'unanswered',sum(x[2] for x in ar),'days to answer median',round(statistics.median(d),1),'mean',round(sum(d)/len(d),1),'p90',round(sorted(d)[int(.9*len(d))],1),'>7d',sum(x>7 for x in d))
byc=collections.defaultdict(list)
for x in ar: byc[cats.get(x[0],'?')].append(x)
for k,v in sorted(byc.items(),key=lambda kv:-len(kv[1])): 
    dd=[x[1] for x in v if x[1] is not None]; print('    ',k,len(v),'unanswered',sum(x[2] for x in v),'median d',round(statistics.median(dd),1) if dd else None)
# tickets with advisor request vs without: resolution
w=[(julianday) for julianday in []]
rw=q("select avg(julianday(t.resolved_at)-julianday(t.created_at)) from tickets t where ticket_id in (select ticket_id from advisor_requests)"); rn=q("select avg(julianday(t.resolved_at)-julianday(t.created_at)) from tickets t where ticket_id not in (select ticket_id from advisor_requests)")
print('  mean days to resolve with advisor request',round(rw[0][0],1),'without',round(rn[0][0],1),'| tickets with request',q("select count(distinct ticket_id) from advisor_requests"))
# 10 by plan
print('10 by plan (n, median first response h, avg sat):')
bp=collections.defaultdict(list)
for t in T.values():
    if t[1] in plan: bp[plan[t[1]][0]].append(t)
for k,v in bp.items():
    fr=[t[6]/60 for t in v if t[6] is not None]; s=[t[9] for t in v if t[9]]
    print('   ',k,len(v),round(statistics.median(fr),1),round(sum(s)/len(s),2))
print('   by channel',q("select channel,count(*),round(avg(first_response_minutes)/60,1) from tickets group by 1"))
print('   tickets without company',sum(1 for t in T.values() if t[1] not in plan))
# 11 churn
print('11 companies',q("select status,count(*) from companies group by 1"))
print('   avg tickets per company: cancelled vs active',q("select c.status,round(count(t.ticket_id)*1.0/count(distinct c.company_id),2),round(avg(t.satisfaction),2) from companies c left join tickets t using(company_id) group by 1"))
print('   tickets per company dist',collections.Counter(min(n,10) for (n,) in q("select count(*) from tickets group by company_id")).most_common())
# 12 escalation destinations
esc=collections.Counter()
for tid,t in T.items():
    if t[4]=='escalated':
        b=' '.join(m[3] for m in msgs[tid] if m[0]=='agent')
        esc['Partner-Management' if 'Partner-Management' in b else 'security team' if 'security team' in b else 'Trust & Safety' if 'Trust & Safety' in b else 'billing team' if 'billing team' in b else 'other/unspecified']+=1
print('12 escalated to:',dict(esc))
print('13 open tickets by category',collections.Counter(cats[tid] for tid,t in T.items() if t[4]=='open').most_common(8), 'created',sorted(t[7][:10] for t in T.values() if t[4]=='open')[:3],'...')
