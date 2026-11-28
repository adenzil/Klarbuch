import json,subprocess,os,sys,tempfile
d=sys.argv[1]
rows=json.load(open('inv.json'))
for r in rows:
    r['ocr']=False
    if r['chars']<50:
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(['pdftoppm','-r','200','-png',os.path.join(d,r['file']),os.path.join(td,'p')],check=True)
            t=''
            for f in sorted(os.listdir(td)):
                t+=subprocess.run(['tesseract',os.path.join(td,f),'-','--psm','6'],capture_output=True,text=True).stdout+'\f'
        r['text']=t; r['ocr']=True; r['chars']=len(t.strip())
json.dump(rows,open('inv2.json','w'))
print(sum(r['ocr'] for r in rows),'ocred; min chars',min(r['chars'] for r in rows if r['ocr']))
