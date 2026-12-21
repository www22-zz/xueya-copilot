from pathlib import Path
raw=Path('reliability/targeted-backend.log').read_bytes()
for enc in ('utf-16','utf-8'):
 try: t=raw.decode(enc); break
 except: continue
lines=t.splitlines()
print('lines',len(lines))
for i,l in enumerate(lines):
 if l.startswith('FAILED') or 'short test summary' in l or 'FAILURES' in l:
  print(i,l[:260])
print('--- first failure block ---')
try:
 idx=next(i for i,l in enumerate(lines) if l.startswith('=') and 'FAILURES' in l)
 print('\n'.join(lines[idx:idx+45]))
except Exception as e: print('no block',e)
