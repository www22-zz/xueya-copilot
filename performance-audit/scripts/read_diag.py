from pathlib import Path
p=Path('test-results/diag-real-rag2.log'); raw=p.read_bytes()
for enc in ('utf-8','utf-16','gbk'):
 try: t=raw.decode(enc); break
 except: continue
for i,l in enumerate(t.splitlines(),1):
 if any(k in l for k in ('timings','route','HTTP','elapsed','status','model')):
  print(str(i)+': '+l[:420])
