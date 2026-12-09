"""Verify manifest integrity, not authenticity or human participation."""
import sys,zipfile,hashlib
with zipfile.ZipFile(sys.argv[1]) as z:
 lines=z.read('SHA256_MANIFEST.txt').decode().splitlines();expected={f:h for h,f in (x.split('  ',1) for x in lines)}
 assert len(z.namelist())==len(set(z.namelist())), 'Duplicate paths'
 assert set(expected)==set(z.namelist())-{'SHA256_MANIFEST.txt'}, 'File list mismatch'
 bad=[f for f,h in expected.items() if hashlib.sha256(z.read(f)).hexdigest()!=h]
 print(f'{len(expected)-len(bad)}/{len(expected)} SHA-256 matches; software-test archive only')
 if bad: raise SystemExit('FAIL: '+', '.join(bad))
