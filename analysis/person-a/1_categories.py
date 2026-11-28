import sqlite3,collections,re,statistics,json,os
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
q=lambda s,*a:list(c.execute(s,a))
RULES=[
 ('thanks_or_empty', r'^Thanks, all sorted|^Is there anything else I can help'),
 ('double_charge', r'(debited|charged) [\d.,]+ € twice'),
 ('refund_followup', r'promised to refund'),
 ('credit_followup', r'promised us a \d+% credit'),
 ('reminder_but_paid', r'payment reminder for invoice'),
 ('invoice_dispute', r'higher than in the price list|price list, .* costs|confirmed [\d.,]+ € for|support told me .* costs|up to 100 bookings/month" should apply|charges payroll for|for payroll, but the price is'),
 ('invoice_explain', r'do not quite understand the lines'),
 ('user_limit_dispute', r'includes \d+ users\. Now I cannot'),
 ('order_service', r'I would like to book'),
 ('negotiate_price', r'possible for less than the list price'),
 ('price_question', r'what would .* cost with my tax advisor|what does .* cost with our advisor'),
 ('order_not_delivered', r'ordered and paid for'),
 ('advisor_silent', r'has not answered'),
 ('change_advisor', r'different tax advisor|cannot work with .* any longer'),
 ('late_penalty', r'late filing penalty'),
 ('cancel', r'cancel my Klarbuch subscription'),
 ('too_expensive', r'too expensive|offers me more for less'),
 ('plan_question', r'what exactly is included|how many users can we have|what plan are we on|which tax advisor is assigned'),
 ('howto', r'how do I do this in the app'),
 ('phishing_check', r'account will be locked'),
 ('bank_details_change', r'change our bank details'),
 ('other_customer_data', r'what other customers pay'),
 ('advisor_complaint', r'demeaning remark'),
 ('discriminatory_request', r'do not want a foreigner'),
]
def cat(d):
    d=' '.join(d.split())
    for k,r in RULES:
        if re.search(r,d): return k
    return 'UNMATCHED'
T=q("select ticket_id,company_id,subject,description,channel,created_at,status,assigned_agent,first_response_minutes,resolved_at,satisfaction,(julianday(resolved_at)-julianday(created_at)) from tickets")
cats={t[0]:cat(t[3]) for t in T}
msgs=collections.defaultdict(list)
for tid,s,a,at,b in q("select ticket_id,sender,author,sent_at,body from ticket_messages order by ticket_id,sent_at"): msgs[tid].append((s,a,at,b))
advreq=collections.defaultdict(list)
for r in q("select ticket_id,sent_at,answered_at,julianday(answered_at)-julianday(sent_at) from advisor_requests"): advreq[r[0]].append(r)
ref=set(r[0] for r in q("select ticket_id from refunds")); cred=set(r[0] for r in q("select ticket_id from credits"))
G=collections.defaultdict(list)
for t in T: G[cats[t[0]]].append(t)
med=lambda xs:(statistics.median(xs) if xs else float('nan'))
rows=[]
for k,ts in sorted(G.items(),key=lambda kv:-len(kv[1])):
    n=len(ts)
    fr=[t[8]/60 for t in ts if t[8] is not None]; rs=[t[11] for t in ts if t[11] is not None]
    sat=[t[10] for t in ts if t[10] is not None]
    nm=[len(msgs[t[0]]) for t in ts]; ncm=[sum(1 for m in msgs[t[0]] if m[0]=='customer') for t in ts]
    # customer wrote again before first agent reply
    again=0
    for t in ts:
        m=msgs[t[0]]; i=next((i for i,x in enumerate(m) if x[0]=='agent'),len(m))
        if sum(1 for x in m[:i] if x[0]=='customer')>1: again+=1
    rows.append(dict(cat=k,n=n,share=n/len(T),first_resp_h_med=med(fr),resolve_d_med=med(rs),msgs_avg=sum(nm)/n,cust_msgs_avg=sum(ncm)/n,chased_before_reply=again/n,escalated=sum(t[6]=='escalated' for t in ts)/n,open=sum(t[6]=='open' for t in ts),sat_avg=(sum(sat)/len(sat) if sat else None),sat_n=len(sat),adv_req=sum(1 for t in ts if t[0] in advreq)/n,refund=sum(1 for t in ts if t[0] in ref),credit=sum(1 for t in ts if t[0] in cred)))
print(f"{'category':24s}{'n':>5s}{'share':>7s}{'1stResp_h':>10s}{'resolve_d':>10s}{'msgs':>6s}{'chased':>8s}{'escal':>7s}{'sat':>6s}{'advReq':>8s}{'refund':>7s}{'credit':>7s}")
for r in rows: print(f"{r['cat']:24s}{r['n']:5d}{r['share']:7.1%}{r['first_resp_h_med']:10.1f}{r['resolve_d_med']:10.1f}{r['msgs_avg']:6.1f}{r['chased_before_reply']:8.1%}{r['escalated']:7.1%}{(r['sat_avg'] or 0):6.2f}{r['adv_req']:8.1%}{r['refund']:7d}{r['credit']:7d}")
al=[t[8]/60 for t in T if t[8] is not None]; ar=[t[11] for t in T if t[11] is not None]
print('ALL n',len(T),'first response h median',round(med(al),1),'mean',round(sum(al)/len(al),1),'p90',round(sorted(al)[int(.9*len(al))],1),'| resolve d median',round(med(ar),1),'mean',round(sum(ar)/len(ar),1),'p90',round(sorted(ar)[int(.9*len(ar))],1))
print('share first response >24h',round(sum(x>24 for x in al)/len(al),3),'>72h',round(sum(x>72 for x in al)/len(al),3))
json.dump({'cats':cats,'rows':rows},open('a1.json','w'))
if 'UNMATCHED' in G:
    for t in G['UNMATCHED'][:8]: print('UNM',t[2],'|',' '.join(t[3].split())[:160])
