import secrets,base64,tempfile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
import os,json,sqlite3,uuid,time,io,csv,zipfile,hashlib,html,threading
from pathlib import Path
from contextlib import contextmanager
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import HTMLResponse,Response,JSONResponse
from weasyprint import HTML
import fitz
from engine import *
from guard import RequestGuard
from importer import extract_preview
BASE=Path(__file__).parent; DB=Path(os.environ.get('R18_DB',str(BASE/'data'/'lab.sqlite3'))); DB.parent.mkdir(parents=True,exist_ok=True)
app=FastAPI(title='THESHIT R18.3 Test Lab',docs_url=None,redoc_url=None,openapi_url=None); lock=threading.RLock()
# Online access must use an owner password. Local tests retain loopback-only operation.
PASSWORD=os.environ.get('R18_PASSWORD',''); REQUIRE_AUTH=os.environ.get('R18_REQUIRE_AUTH')=='1'
if REQUIRE_AUTH and len(PASSWORD)<16:raise RuntimeError('R18_PASSWORD must be at least 16 characters for remote access')
@app.middleware('http')
async def owner_access(request:Request,call_next):
 if request.url.path=='/healthz':return JSONResponse({'status':'ok','scope':'software-test-only'})
 if PASSWORD:
  try:
   scheme,encoded=request.headers.get('authorization','').split(' ',1)
   user,pw=base64.b64decode(encoded,validate=True).decode().split(':',1)
   ok=scheme.lower()=='basic' and secrets.compare_digest(user.encode(),b'owner') and secrets.compare_digest(pw.encode(),PASSWORD.encode())
  except (ValueError,UnicodeError):ok=False
  if not ok:return Response('Owner login required',status_code=401,headers={'WWW-Authenticate':'Basic realm="THESHIT Test Lab"','Cache-Control':'no-store'})
 if request.method not in ('GET','HEAD','OPTIONS') and not request.headers.get('content-type','').startswith('application/json'):
  return JSONResponse({'detail':'JSON required'},status_code=415)
 if request.method=='POST' and request.headers.get('origin') not in (None,str(request.base_url).rstrip('/')):return Response(status_code=403)
 if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get('sec-fetch-site')=='cross-site':return JSONResponse({'detail':'Cross-site request blocked'},status_code=403)
 response=await call_next(request);response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff';response.headers['X-Frame-Options']='DENY';return response

@contextmanager
def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
 try:
  with c:yield c
 finally:c.close()
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,schema TEXT NOT NULL);CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),schema TEXT NOT NULL,config TEXT NOT NULL,source TEXT NOT NULL,started TEXT NOT NULL,ended TEXT,expected INTEGER NOT NULL);CREATE TABLE IF NOT EXISTS records(run TEXT NOT NULL REFERENCES runs(id),seq INTEGER NOT NULL,payload TEXT NOT NULL,sha TEXT NOT NULL,PRIMARY KEY(run,seq));''')
 c.execute('CREATE TABLE IF NOT EXISTS seals(run TEXT PRIMARY KEY REFERENCES runs(id),digest TEXT NOT NULL)')
 for f in (BASE/'examples').glob('*.json'):c.execute('INSERT OR IGNORE INTO projects VALUES(?,?)',(f.stem,canonical(validate_schema(json.loads(f.read_text())))))

def err(e):raise HTTPException(400,str(e))
def project(c,p):
 row=c.execute('SELECT schema FROM projects WHERE id=?',(p,)).fetchone()
 if row is None:raise HTTPException(404,'Project not found')
 return json.loads(row[0])
def submit(c,r,seq,s,a,source):
 # Shared validation and storage path for both manually entered test answers and generated answers.
 start=now();tick=time.perf_counter_ns();validate_answers(s,a);end=now()
 payload={'run_id':r,'record_id':f'TEST-{seq:04d}','source':source,'data_class':'TEST_ONLY_NOT_RESEARCH_PARTICIPATION','answers':a,'validation_started_utc':start,'validation_ended_utc':end,'validation_elapsed_ns':time.perf_counter_ns()-tick,'stored_event_utc':now()}
 h=digest(payload);c.execute('INSERT INTO records VALUES(?,?,?,?)',(r,seq,canonical(payload),h));back=c.execute('SELECT payload,sha FROM records WHERE run=? AND seq=?',(r,seq)).fetchone()
 if json.loads(back[0])!=payload or back[1]!=digest(json.loads(back[0])):raise RuntimeError('Read-back mismatch')
 return payload

def create_run(pid,config,manual=None):
 with lock,db() as c:
  config={**config,'_engine_version':'R18.6'};s=project(c,pid)
  assumptions=dict(s.get('assumptions',{}))
  for k in ('weights','conditional_weights','population_counts'):
   if k in config and config[k]!=s.get(k):assumptions[k]={'source':'owner run override','status':'UNVERIFIED_ASSUMPTION'}
  config['assumptions']=assumptions
  r=uuid.uuid4().hex;start=now();source='MANUAL_TEST' if manual is not None else 'SYNTHETIC'
  rows=[validate_answers(s,manual)] if manual is not None else generate(s,config)
  c.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',(r,pid,canonical(s),canonical(config),source,start,None,len(rows)))
  for i,a in enumerate(rows,1):submit(c,r,i,s,a,source)
  c.execute('UPDATE runs SET ended=? WHERE id=?',(now(),r))
  row=dict(c.execute('SELECT * FROM runs WHERE id=?',(r,)).fetchone())
  hashes=[x[0] for x in c.execute('SELECT sha FROM records WHERE run=? ORDER BY seq',(r,))]
  c.execute('INSERT INTO seals VALUES(?,?)',(r,digest([row,hashes])))
 return r

def get_run(r):
 try:return read_run(r)
 except (ValueError,KeyError,TypeError,AttributeError):raise HTTPException(409,'Malformed stored run')

def read_run(r):
 with db() as c:
  row=c.execute('SELECT * FROM runs WHERE id=?',(r,)).fetchone()
  if not row:raise HTTPException(404,'Run not found')
  d=dict(row);seal=c.execute('SELECT digest FROM seals WHERE run=?',(r,)).fetchone()
  hashes=[x[0] for x in c.execute('SELECT sha FROM records WHERE run=? ORDER BY seq',(r,))]
  d['integrity']='legacy_unsealed' if not seal else ('verified' if seal[0]==digest([dict(row),hashes]) else 'failed')
  d['schema']=json.loads(d['schema']);d['config']=json.loads(d['config']);records=[{'record':json.loads(x[0]),'sha256':x[1]} for x in c.execute('SELECT payload,sha FROM records WHERE run=? ORDER BY seq',(r,))]
 d.update(schema_sha256=digest(d['schema']),config_sha256=digest(d['config']),records_sha256=digest(hashes),engine_version=d['config'].get('_engine_version','legacy'))
 return d,records

def verify(d,records):
 meta={k:d[k] for k in ('engine_version','schema_sha256','config_sha256','records_sha256')}
 if d['integrity']!='verified':return {**meta,'status':'FAIL','integrity_level':'LEGACY_UNBOUND' if d['integrity']=='legacy_unsealed' else 'INVALID'}
 try:return verify_records(d,records,meta)
 except (ValueError,KeyError,TypeError,AttributeError):return {'status':'FAIL','integrity_level':'INVALID'}

def verify_records(d,records,meta):
 checks=[]
 for i,item in enumerate(records,1):
  r=item['record'];valid=True
  try:validate_answers(d['schema'],r['answers'])
  except ValueError:valid=False
  checks.append({'id':r['record_id'],'valid_codes':valid,'hash_ok':digest(r)==item['sha256'],'identity_ok':r['run_id']==d['id'] and r['record_id']==f'TEST-{i:04d}' and r['source']==d['source'] and r['data_class']=='TEST_ONLY_NOT_RESEARCH_PARTICIPATION'})
 replay=None
 if d['integrity']=='verified' and d['source']=='SYNTHETIC':replay=generate(d['schema'],d['config'])==[x['record']['answers'] for x in records]
 ok=d['integrity']=='verified' and len(records)==d['expected'] and all(all(v for k,v in x.items() if k!='id') for x in checks) and replay is not False
 return {**meta,'rule_flags':{r['flag_var']:sum(derived(d['schema'],x['record']['answers'])[r['flag_var']]==1 for x in records) for r in d['schema'].get('rules',[])},'status':'PASS' if ok else 'FAIL','expected':d['expected'],'records':len(records),'answer_cells':len(records)*len(d['schema']['questions']),'replay_matches':replay,'checks':checks,'scope':'Integrity and reproducibility of software test; not a digital signature; not proof of human participation.'}

@app.get('/',response_class=HTMLResponse)
def home():return (BASE/'static'/'index.html').read_text()
@app.get('/api/projects')
def projects():
 with db() as c:return [{'id':x[0],'schema':json.loads(x[1])} for x in c.execute('SELECT * FROM projects ORDER BY id')]
@app.post('/api/import-preview')
def import_preview(body:dict):
 try:return extract_preview(body.get('filename'),body.get('base64'))
 except (ValueError,TypeError) as e:err(e)

@app.post('/api/projects')
def add_project(s:dict):
 try:validate_schema(s);s.pop('revision_sha256',None);s['revision_sha256']=digest(s);p=uuid.uuid4().hex[:12];
 except (ValueError,KeyError,TypeError,AttributeError) as e:err(e)
 with db() as c:c.execute('INSERT INTO projects VALUES(?,?)',(p,canonical(s)))
 return {'id':p}
@app.post('/api/run/{pid}')
def run(pid:str,cfg:dict):
 try:return {'run_id':create_run(pid,cfg)}
 except (ValueError,KeyError,TypeError,OverflowError) as e:err(e)
@app.post('/api/answer/{pid}')
def answer(pid:str,body:dict):
 if not isinstance(body.get('answers'),dict):raise HTTPException(400,'Answer object required')
 try:return {'run_id':create_run(pid,{'n':1,'manual_test':True},manual=body['answers'])}
 except (ValueError,KeyError,TypeError) as e:err(e)
@app.get('/api/runs')
def runs():
 with db() as c:return [dict(r) for r in c.execute('SELECT id,project,source,started,ended,expected FROM runs ORDER BY started DESC LIMIT 100')]
@app.get('/api/run/{r}')
def detail(r:str):
 d,rs=get_run(r)
 v=verify(d,rs)
 if v['status']!='PASS':return {'run':{'id':r},'records':[],'analysis':None,'verification':v}
 return {'run':d,'records':rs,'analysis':analyze(d['schema'],[x['record']['answers'] for x in rs]),'verification':v}

def receipt(d,item):
 r=item['record'];a=r['answers'];e=lambda s:html.escape(str(s));rows=[]
 for q in d['schema']['questions']:
  v=a[q['id']];label=next((o['label'] for o in q['options'] if o['code']==v), q.get('missing_labels',{}).get(str(v),'missing'));rows.append(f'<tr><td>{e(q["id"])}</td><td>{e(q["text"])}</td><td>{e(v)} — {e(label)}</td></tr>')
 return f'''<!doctype html><html lang="th"><meta charset="utf-8"><style>@page{{size:A4;margin:13mm;@bottom-center{{content:"TEST ONLY • " counter(page);font-size:9pt;color:#687681}}}}body{{font:9pt "Noto Looped Thai",sans-serif;color:#153345}}h1{{font-size:18pt;margin:4px 0}}.notice{{background:#f2f5f7;border:2px solid #304b58;padding:9px;font-weight:bold}}table{{border-collapse:collapse;width:100%;margin-top:9px}}td,th{{border-bottom:1px solid #c6d3d9;padding:3px;text-align:left;vertical-align:top}}th{{background:#e9eff2}}tr{{break-inside:avoid}}.meta{{font-size:9pt;overflow-wrap:anywhere}}</style><div class="notice">SOFTWARE TEST RECORD • {e(r['source'])}<br>ข้อมูลทดสอบระบบ ไม่ใช่หลักฐานการเข้าร่วมวิจัยของมนุษย์</div><h1>Response inspection</h1><b>{e(d['schema']['title'])}</b><p class="meta">Run: {e(d['id'])} / {e(r['record_id'])}<br>Recorded event (UTC): {e(r['stored_event_utc'])}<br>Record SHA-256: {e(item['sha256'])}</p><table><thead><tr><th>ID</th><th>Question</th><th>Stored answer</th></tr></thead><tbody>{''.join(rows)}</tbody></table></html>'''
@app.get('/api/run/{r}/record/{seq}',response_class=HTMLResponse)
def record(r:str,seq:int):
 d,rs=get_run(r)
 if d['integrity']!='verified' or verify(d,rs)['status']!='PASS':raise HTTPException(409,'Integrity verification required')
 if not 1<=seq<=len(rs):raise HTTPException(404,'Record not found')
 return receipt(d,rs[seq-1])
@app.get('/api/run/{r}/record/{seq}/pdf')
def record_pdf(r:str,seq:int):
 d,rs=get_run(r)
 if d['integrity']!='verified' or verify(d,rs)['status']!='PASS':raise HTTPException(409,'Integrity verification required')
 if not 1<=seq<=len(rs):raise HTTPException(404,'Record not found')
 return Response(HTML(string=receipt(d,rs[seq-1])).write_pdf(),media_type='application/pdf')

def csv_bytes(rows,keys):
 o=io.StringIO();w=csv.DictWriter(o,keys);w.writeheader();w.writerows(rows);return o.getvalue().encode('utf-8-sig')
@app.get('/api/run/{r}/export')
async def export(request:Request,r:str,pdf:bool=False,images:bool=False):
 import asyncio
 from starlette.concurrency import run_in_threadpool
 cancelled=threading.Event()
 async def watch_disconnect():
  while True:
   if (await request.receive())['type']=='http.disconnect':
    cancelled.set()
    return
 if not export_slots.acquire(blocking=False):raise HTTPException(429,'An export is already running')
 watcher=asyncio.create_task(watch_disconnect())
 try:return await run_in_threadpool(build_export,r,pdf,images,cancelled)
 finally:
  cancelled.set()
  watcher.cancel()
  export_slots.release()

export_slots=threading.BoundedSemaphore(1)
def build_export(r,pdf,images,cancelled):
 d,rs=get_run(r)
 if d['integrity']!='verified':raise HTTPException(409,'Run metadata unavailable or inconsistent')
 v=verify(d,rs)
 if v['status']!='PASS':raise HTTPException(409,'Run failed integrity verification')
 a=[x['record']['answers'] for x in rs];s=d['schema'];base={'README.txt':b'TEST ONLY: generated or manually entered software-test records, not human research participation. Times are software event timestamps. SHA256 detects file changes only.\n'}
 for name,obj in [('run.json',d),('records.json',rs),('analysis.json',analyze(s,a)),('verification.json',v)]:base[name]=canonical(obj).encode()
 # A separate release summary contains only one-way category counts. Withhold
 # the entire table if a small cell could be recovered from the denominator.
 public_summary={'scope':'SYNTHETIC / MANUAL_TEST software diagnostics','run_id':r,
                 'source':d['source'],'tables':json.loads(base['analysis.json'])['suppressed_cells']}
 base['SUMMARY_disclosure_checked.json']=canonical(public_summary).encode()
 keys=[q['id'] for q in s['questions']];g=list(groups(s));raw=[];jam=[]
 for x in rs:
  rec=x['record'];a=rec['answers'];meta={'record_id':rec['record_id'],'source':rec['source'],'run_id':r};raw.append({**meta,**a});clean={q['id']:None if a[q['id']] in q.get('missing',[]) else a[q['id']] for q in s['questions']};jam.append({**meta,**derived(s,a),**clean,**{k+'_M':v for k,v in score(s,a).items()},**{k+'_S':v for k,v in score(s,a,True).items()}})
 cols=['record_id','source','run_id']+keys;base['TEST_raw.csv']=csv_bytes(raw,cols);base['TEST_jamovi.csv']=csv_bytes(jam,cols+['STRAIGHT']+[r['flag_var'] for r in s.get('rules',[])]+[k+'_M' for k in g]+[k+'_S' for k in g]);hashes={f:hashlib.sha256(b).hexdigest() for f,b in base.items()}
 fd,path=tempfile.mkstemp(suffix='.zip');os.close(fd)
 try:
  with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
   for f,b in base.items():z.writestr(f,b)
   if pdf:
    part={}
    for number,item in enumerate(rs,1):
     if cancelled.is_set():raise HTTPException(499,'Export cancelled')
     f='receipts/'+item['record']['record_id']+'.pdf'
     try:report=HTML(string=receipt(d,item)).write_pdf()
     except Exception as exc:raise HTTPException(503,'PDF rendering failed: '+item['record']['record_id']) from exc
     z.writestr(f,report);hashes[f]=hashlib.sha256(report).hexdigest()
     part[f]=hashes[f]
     if images:
      with fitz.open(stream=report,filetype='pdf') as doc:
       for pi,page in enumerate(doc,1):
        name=f'rendered_test_reports/{item["record"]["record_id"]}_p{pi:02d}.png'
        blob=page.get_pixmap(matrix=fitz.Matrix(1.3,1.3),alpha=False).tobytes('png')
        z.writestr(name,blob);hashes[name]=hashlib.sha256(blob).hexdigest()
        part[name]=hashes[name]
     if number%20==0 or number==len(rs):
      name=f'parts/{(number-1)//20+1:03d}.json'
      payload=canonical({'run_id':r,'source':d['source'],'schema_sha256':d['schema_sha256'],'config_sha256':d['config_sha256'],'records_sha256':d['records_sha256'],'files':part}).encode()
      z.writestr(name,payload);hashes[name]=hashlib.sha256(payload).hexdigest();part={}
   z.writestr('SHA256_MANIFEST.txt',''.join(f'{h}  {f}\n' for f,h in sorted(hashes.items())))
  return TemporaryArchive(path,media_type='application/zip',filename='R18_TEST_'+r[:12]+'.zip')
 except OSError as exc:
  Path(path).unlink(missing_ok=True)
  if exc.errno==28:raise HTTPException(507,'Insufficient temporary storage') from exc
  raise
 except BaseException:
  Path(path).unlink(missing_ok=True)
  raise

class TemporaryArchive(FileResponse):
 async def __call__(self,scope,receive,send):
  try:await super().__call__(scope,receive,send)
  finally:Path(self.path).unlink(missing_ok=True)

app.add_middleware(RequestGuard, remote=REQUIRE_AUTH)
