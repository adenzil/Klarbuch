import sqlite3,collections,re,statistics,json,os
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
q=lambda s,*a:list(c.execute(s,a))
cats=json.load(open('a1.json'))['cats']
T={t[0]:t for t in q("select ticket_id,company_id,subject,description,status,assigned_agent,first_response_minutes,created_at,resolved_at,satisfaction from tickets")}
for tid,t in T.items():
    d=' '.join(t[3].split())
    if d.startswith('Is there anything else'): cats[tid]='plan_question'
    elif d.startswith('Thanks, all sorted'): cats[tid]='thanks_only'
    elif 'what our last invoice was for' in d: cats[tid]='plan_question'
json.dump(cats,open('cats.json','w'))
msgs=collections.defaultdict(list)
for tid,s,a,at,b in q("select ticket_id,sender,author,sent_at,body from ticket_messages order by ticket_id,sent_at"): msgs[tid].append((s,a,at,' '.join(b.split())))
def tmpl(b):
    b=re.sub(r'R-ADV-\d+-\d+|KB-\d+-\d+','<inv>',b); b=re.sub(r'\d{4}-\d{2}-\d{2}','<date>',b); b=re.sub(r'[\d.,]*\d\s?€','<amt>',b); b=re.sub(r'\d+ ?%','<pct>',b); b=re.sub(r'\b\d+\b','<n>',b)
    return b
print('=== first agent reply templates per category (top 6) ===')
G=collections.defaultdict(list)
for tid,k in cats.items(): G[k].append(tid)
for k in ['too_expensive','late_penalty','advisor_silent','plan_question','user_limit_dispute','reminder_but_paid','credit_followup','refund_followup','other_customer_data','discriminatory_request','bank_details_change','advisor_complaint','phishing_check','change_advisor','invoice_explain','howto','cancel','double_charge','thanks_only']:
    cn=collections.Counter()
    for tid in G[k]:
        r=next((m[3] for m in msgs[tid] if m[0]=='agent'),'<NO AGENT REPLY>')
        t=tmpl(r)
        if k in('howto',): t=t[:25]
        cn[t[:150]]+=1
    print(f'-- {k} (n={len(G[k])}, {len(cn)} distinct)')
    for t,n in cn.most_common(6): print(f'     {n:4d}  {t}')
