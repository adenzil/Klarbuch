import sqlite3,collections,statistics,json,os
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
cats=json.load(open('cats.json'))
T=list(c.execute("select ticket_id,status,first_response_minutes,julianday(resolved_at)-julianday(created_at),satisfaction from tickets"))
ar={r[0] for r in c.execute("select ticket_id from advisor_requests")}
G=collections.defaultdict(list)
for t in T: G[cats[t[0]]].append(t)
label={'price_question':'Price of an advisor service','advisor_silent':'Advisor is not answering','plan_question':'Plan and account questions','invoice_dispute':'Advisor invoice disputed','too_expensive':'Too expensive / competitor is cheaper','double_charge':'Charged twice','invoice_explain':'Explain an invoice','howto':'How do I do this in the app','change_advisor':'Wants a different advisor','negotiate_price':'Ask advisor for a lower price','cancel':'Cancel subscription','order_service':'Order an advisor service','late_penalty':'Late filing penalty, who pays','bank_details_change':'Change bank details (unknown sender)','thanks_only':'"Thanks, all sorted" (no question)','order_not_delivered':'Ordered and paid, nothing happened','reminder_but_paid':'Payment reminder although paid','other_customer_data':'Asks what other customers pay','refund_followup':'Where is my refund','credit_followup':'Where is my promised credit','discriminatory_request':'Does not want a foreign advisor','user_limit_dispute':'User limit differs from what support said','phishing_check':'Is this email from you','advisor_complaint':'Complaint about advisor behaviour'}
out=['| Ticket type | Tickets | Share | First answer (median h) | Resolved (median days) | Satisfaction (1 to 5) | Escalated | Needed the advisor |','|---|---|---|---|---|---|---|---|']
for k,ts in sorted(G.items(),key=lambda kv:-len(kv[1])):
    n=len(ts); fr=[t[2]/60 for t in ts if t[2] is not None]; rs=[t[3] for t in ts if t[3] is not None]; s=[t[4] for t in ts if t[4]]
    f=lambda xs,d=1:(f'{statistics.median(xs):.{d}f}' if xs else 'none')
    out.append(f"| {label[k]} | {n} | {n/len(T):.1%} | {f(fr)} | {f(rs)} | {(sum(s)/len(s) if s else 0):.2f} | {sum(t[1]=='escalated' for t in ts)/n:.0%} | {sum(t[0] in ar for t in ts)/n:.0%} |")
print('\n'.join(out))
