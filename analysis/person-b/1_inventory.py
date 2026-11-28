import sys, os, hashlib, subprocess, json, collections
d=sys.argv[1]
rows=[]
for f in sorted(os.listdir(d)):
    p=os.path.join(d,f)
    h=hashlib.md5(open(p,'rb').read()).hexdigest()
    txt=subprocess.run(['pdftotext','-layout',p,'-'],capture_output=True,text=True).stdout
    info=subprocess.run(['pdfinfo',p],capture_output=True,text=True).stdout
    pages=[l.split()[-1] for l in info.splitlines() if l.startswith('Pages')]
    imgs=subprocess.run(['pdfimages','-list',p],capture_output=True,text=True).stdout.count('\n')-2
    rows.append(dict(file=f,md5=h,chars=len(txt.strip()),pages=int(pages[0]) if pages else None,imgs=max(imgs,0),text=txt))
json.dump(rows,open(sys.argv[2],'w'))
print('files',len(rows))
byh=collections.defaultdict(list)
for r in rows: byh[r['md5']].append(r['file'])
dups={k:v for k,v in byh.items() if len(v)>1}
print('unique by bytes',len(byh),'dup groups',len(dups),'extra copies',sum(len(v)-1 for v in dups.values()))
for v in dups.values(): print('  ',v)
notext=[r for r in rows if r['chars']<50]
print('no text layer (<50 chars):',len(notext))
for r in notext: print('  ',r['file'],r['chars'],r['pages'],r['imgs'])
print('pages dist',collections.Counter(r['pages'] for r in rows))
import statistics
print('chars median',statistics.median(r['chars'] for r in rows))
