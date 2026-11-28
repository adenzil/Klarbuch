import os
import json,re,sqlite3,collections,unicodedata
rows=json.load(open('inv2.json'))
c=sqlite3.connect('file:'+os.environ.get('KLARBUCH_DB','source/snapshot.db')+'?mode=ro',uri=True)
adv=[dict(zip(['id','name','firm','city','email'],r)) for r in c.execute('select advisor_id,name,firm,city,email from advisors')]
byemail={a['email']:a for a in adv}
def norm(s): return re.sub(r'[^a-z]','',unicodedata.normalize('NFKD',s.lower()).encode('ascii','ignore').decode())
for r in rows:
    t=r['text']
    m=re.search(r'Tax advisor\s+(.+?)\s+·\s+(.+?)\s+·\s+(\+[\d ]+?)\s+·\s+(\S+@\S+)',t)
    r['adv_name']=r['city']=r['email']=None
    if m: r['adv_name'],r['city'],r['email']=m.group(1).strip(),m.group(2).strip(),m.group(4).strip()
    vf=re.findall(r'valid from (\d{4}-\d{2}-\d{2})',t)
    r['valid_from']=sorted(set(vf))
    r['newsletter']='newsletter' in t.lower()
    r['terms']='General terms of engagement' in t
    r['layout']=('glance' if 'Fees at a glance' in t else 'letter' if 'Dear Sir or Madam' in t else 'numbered' if re.search(r'\n\s*01\.',t) else 'other')
    r['advisor_id']=None
    if r['email'] in byemail: r['advisor_id']=byemail[r['email']]['id']
    else:
        # fallback: fuzzy on name+city in normalized text (for OCR)
        nt=norm(t[:400])
        cands=[a for a in adv if norm(a['name']) in nt]
        if len(cands)==1: r['advisor_id']=cands[0]['id']
        elif len(cands)>1:
            c2=[a for a in cands if norm(a['city']) in nt]
            if len(c2)==1: r['advisor_id']=c2[0]['id']
json.dump(rows,open('inv3.json','w'))
print('matched to advisor:',sum(1 for r in rows if r['advisor_id']),'/',len(rows))
print('unmatched:');[print('  ',r['file'],'| ocr' if r['ocr'] else '','|',r['adv_name'],r['email']) for r in rows if not r['advisor_id']]
print('layout',collections.Counter((r['layout'],r['ocr']) for r in rows))
print('newsletters',sum(r['newsletter'] for r in rows),'with terms',sum(r['terms'] for r in rows))
print('valid_from counts',collections.Counter(tuple(r['valid_from']) for r in rows))
ids=collections.Counter(r['advisor_id'] for r in rows if r['advisor_id'])
print('advisors covered',len(ids),'of',len(adv)); print('files per advisor dist',collections.Counter(ids.values()))
missing=[a for a in adv if a['id'] not in ids]; print('advisors without any PDF',len(missing),[ (a['id'],a['firm']) for a in missing][:30])
