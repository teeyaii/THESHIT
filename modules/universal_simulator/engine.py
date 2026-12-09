"""Universal synthetic test engine. No participant data collection."""
import re,math,json,hashlib,random,datetime
import numpy as np
import statsmodels.api as sm
from scipy.stats import pearsonr, shapiro
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.stattools import durbin_watson
from statsmodels.stats.outliers_influence import variance_inflation_factor
from collections import Counter

def canonical(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(x): return hashlib.sha256(canonical(x).encode()).hexdigest()
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds')
def groups(s):
 g={}
 for q in s['questions']:
  if q['kind']=='scale':g.setdefault(q['group'],[]).append(q)
 return g

def validate_schema(s):
 if not isinstance(s,dict) or not isinstance(s.get('title'),str) or not s['title'].strip(): raise ValueError('Project title required')
 qs=s.get('questions'); ids=set()
 if not isinstance(qs,list) or not 1<=len(qs)<=200: raise ValueError('1–200 questions required')
 for q in qs:
  k=q.get('id','')
  if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',k) or k in ids or k in {'record_id','source','run_id','STRAIGHT'}:raise ValueError('Invalid or duplicate question ID: '+k)
  ids.add(k)
  if q.get('kind') not in ['scale','category'] or not isinstance(q.get('text'),str) or not q['text'].strip():raise ValueError('Invalid question: '+k)
  opts=q.get('options',[]); codes=[x['code'] for x in opts]; miss=q.get('missing',[])
  if not 2<=len(codes)<=30 or any(type(c)!=int for c in codes+miss) or len(set(codes+miss))!=len(codes)+len(miss) or any(not isinstance(x.get('label'),str) for x in opts):raise ValueError('Invalid options/missing codes: '+k)
  if q['kind']=='scale' and (not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',q.get('group','')) or codes!=sorted(codes) or len(codes)<3):raise ValueError('Scale requires group and ascending codes')
 g=groups(s); p=s.get('predictors',[]); y=s.get('outcome')
 if not isinstance(p,list) or len(p)!=len(set(p)) or any(k not in g for k in p) or (y is not None and y not in g) or y in p:raise ValueError('Invalid model configuration')
 if any(k+'_M' in ids or k+'_S' in ids for k in g):raise ValueError('Score ID collision')
 field=s.get('population_field'); lookup={q['id']:q for q in qs}
 if field and (field not in lookup or lookup[field]['kind']!='category'):raise ValueError('Population field must be categorical')
 rule=s.get('zero_rule')
 if rule is not None:
  if not isinstance(rule,dict) or set(rule)!={'field','target','values','code'}:raise ValueError('Invalid zero_rule')
  field,target=rule['field'],rule['target']
  if field not in lookup or target not in lookup or field==target:raise ValueError('Invalid zero_rule references')
  def codes(k):return [o['code'] for o in lookup[k]['options']]
  if not isinstance(rule['values'],list) or not rule['values'] or any(type(v)!=int or v not in codes(field) for v in rule['values']) or type(rule['code'])!=int or rule['code'] not in codes(target):raise ValueError('Invalid zero_rule codes')
 used=ids|{'STRAIGHT','source','record_id','run_id'}|{k+suffix for k in g for suffix in ('_M','_S')}
 rule_ids=set()
 for r in s.get('rules',[]):
  if r['on_violation'] not in ('reject','flag') or r.get('generator','observe') not in ('observe','enforce'):raise ValueError('Invalid rule mode')
  for clause in (r['when'],r['require']):
   options={o['code'] for o in lookup[clause['field']]['options']}
   if not isinstance(clause['in'],list) or not clause['in'] or any(type(v)!=int or v not in options for v in clause['in']):raise ValueError('Invalid rule codes')
  if r['id'] in rule_ids or r['flag_var'] in used or not re.fullmatch('[A-Za-z][A-Za-z0-9_]*',r['flag_var']):raise ValueError('Rule identifier collision')
  rule_ids.add(r['id']);used.add(r['flag_var'])
 for k in ('weights','population_counts','conditional_weights'):
  if k in s:
   provenance=s.get('assumptions',{}).get(k,{})
   if not all(isinstance(provenance.get(v),str) and provenance[v].strip() for v in ('source','status')):raise ValueError('Missing assumption provenance: '+k)
 spec=s.get('reporting',{})
 if not isinstance(spec,dict) or not isinstance(spec.get('comparison_fields',[]),list):raise ValueError('Invalid reporting fields')
 for k in spec.get('comparison_fields',[])+([spec['missing_group']] if 'missing_group' in spec else []):
  if k not in lookup or lookup[k]['kind']!='category':raise ValueError('Invalid reporting field')
 validate_config(s,s)
 return s

def validate_config(s,c):
 qs={q['id']:q for q in s['questions']}
 field=s.get('population_field')
 codes={str(o['code']) for o in qs[field]['options']} if field else set()
 def mapping(v):
  if not isinstance(v,dict):raise ValueError('Configuration requires a mapping')
  return v
 def weights(v):
  for k,w in mapping(v).items():
   if k not in qs or qs[k]['kind']!='category' or not isinstance(w,list) or len(w)!=len(qs[k]['options']) or any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in w) or not 0<sum(w)<float('inf'):raise ValueError('Invalid weights: '+k)
 weights(c.get('weights',{}))
 for k,by_code in mapping(c.get('conditional_weights',{})).items():
  if k!=field:raise ValueError('Invalid conditional field')
  for code,w in mapping(by_code).items():
   if code not in codes:raise ValueError('Invalid conditional code')
   weights(w)
 if 'population_counts' in c:
  counts=mapping(c['population_counts'])
  if set(counts)!=codes or any(type(v)!=int or v<0 for v in counts.values()) or not sum(counts.values()):raise ValueError('Invalid population counts')

def derived(s,a):
 qs={q['id']:q for q in s['questions']}
 vals=[a[k] for k,q in qs.items() if q['kind']=='scale']
 complete=all(a[k] not in q.get('missing',[]) for k,q in qs.items() if q['kind']=='scale')
 out={'STRAIGHT':int(complete and len(set(vals))==1)}
 for r in s.get('rules',[]):
  x,y=r['when'],r['require']
  missing=any(a[t['field']] in qs[t['field']].get('missing',[]) for t in (x,y))
  out[r['flag_var']]=None if missing else int(a[x['field']] in x['in'] and a[y['field']] not in y['in'])
 return out

def validate_answers(s,a):
 if not isinstance(a,dict) or set(a)!=set(q['id'] for q in s['questions']):raise ValueError('Answer fields must match questionnaire exactly')
 for q in s['questions']:
  v=a[q['id']]
  if type(v)!=int or v not in [x['code'] for x in q['options']]+q.get('missing',[]):raise ValueError('Invalid answer: '+q['id'])
 rule=s.get("zero_rule")
 if rule and a[rule["field"]] in rule["values"] and a[rule["target"]]!=rule["code"]:raise ValueError("Answers violate zero_rule")
 flags=derived(s,a)
 if any(r['on_violation']=='reject' and flags[r['flag_var']]==1 for r in s.get('rules',[])):raise ValueError('Cross-field rule violation')
 return a

def allocate(n,w):
 w=np.asarray(w,dtype=float)
 if not len(w) or not np.isfinite(w).all() or (w<0).any() or w.sum()<=0:raise ValueError('Invalid population weights')
 exact=n*w/w.sum(); out=np.floor(exact).astype(int)
 for j in np.argsort(-(exact-out),kind='stable')[:n-int(out.sum())]:out[j]+=1
 return out.tolist()

def generate(s,c):
 validate_config(s,c)
 n=c.get('n');seed=c.get('seed');rho=c.get('rho',.2);loading=c.get('loading',.8);missing=c.get('missing',.02);unsure=c.get('unsure',.02)
 if type(n)!=int or not 1<=n<=2000 or type(seed)!=int or not 0<=seed<=2**32-1:raise ValueError('n=1–2000, seed=0–4294967295')
 if not 0<=rho<1 or not 0<loading<1 or not 0<=missing<=1 or not 0<=unsure<=1:raise ValueError('Invalid model parameters')
 p=s.get('predictors',[]);y=s.get('outcome');eff=c.get('effects',[.2]*len(p))
 if len(eff)!=len(p) or any(not math.isfinite(v) or abs(v)>1 for v in eff):raise ValueError('Invalid effects')
 rng=random.Random(seed); qs=s['questions']; g=groups(s); field=s.get('population_field'); counts=c.get('population_counts',s.get('population_counts',{})); weights=c.get('weights',s.get('weights',{})); conditional=c.get('conditional_weights',s.get('conditional_weights',{})); pop=[None]*n
 if field:
  codes=[o['code'] for q in qs if q['id']==field for o in q['options']]
  if set(counts)!=set(map(str,codes)) or any(type(v)!=int or v<0 for v in counts.values()) or n>sum(counts.values()):raise ValueError('Population counts must cover all groups and n cannot exceed total')
  pop=[v for v,k in zip(codes,allocate(n,[counts[str(v)] for v in codes])) for _ in range(k)];rng.shuffle(pop)
 rows=[]
 for i in range(n):
  a={};common=rng.gauss(0,1);traits={k:math.sqrt(rho)*common+math.sqrt(1-rho)*rng.gauss(0,1) for k in g}
  if y and p:traits[y]=sum(traits[k]*b for k,b in zip(p,eff))+rng.gauss(0,1)
  for q in qs:
   k=q['id'];codes=[o['code'] for o in q['options']]; miss=q.get('missing',[])
   if k==field:v=pop[i]
   elif q['kind']=='category':
    w=conditional.get(field,{}).get(str(pop[i]),{}).get(k,weights.get(k,[1]*len(codes)))
    if len(w)!=len(codes):raise ValueError('Weight length mismatch: '+k)
    allocate(1,w);v=rng.choices(codes,weights=w,k=1)[0]
   else:
    z=loading*traits[q['group']]+math.sqrt(1-loading**2)*rng.gauss(0,1)
    from statistics import NormalDist
    u=NormalDist().cdf(z);v=codes[min(len(codes)-1,int(u*len(codes)))]
    if len(miss)>1 and rng.random()<unsure:v=miss[0]
    if miss and rng.random()<missing:v=miss[-1]
   a[k]=v
  rule=s.get('zero_rule')
  if rule and a.get(rule['field']) in rule['values']:a[rule['target']]=rule['code']
  for rule in s.get('rules',[]):
   if rule.get('generator')=='enforce' and derived(s,a)[rule['flag_var']]==1:a[rule['require']['field']]=rule['require']['in'][0]
  validate_answers(s,a);rows.append(a)
 return rows

def score(s,a,relaxed=False):
 out={}
 for k,qs in groups(s).items():
  vals=[a[q['id']] for q in qs if a[q['id']] not in q.get('missing',[])]; required=max(1,len(qs)-int(relaxed))
  out[k]=float(np.mean(vals)) if len(vals)>=required else None
 return out

def finite(x):
 if isinstance(x,dict):return {k:finite(v) for k,v in x.items()}
 if isinstance(x,(list,tuple,np.ndarray)):return [finite(v) for v in x]
 if isinstance(x,(np.floating,float)):return float(x) if math.isfinite(x) else None
 if isinstance(x,np.integer):return int(x)
 return x

def model(scores,p,y):
 rows=[r for r in scores if all(r[k] is not None for k in p+[y])];n=len(rows)
 if not p or not y or n<=len(p)+2:return {'status':'insufficient cases/model','n':n},[]
 x=np.array([[r[k] for k in p] for r in rows]);v=np.array([r[y] for r in rows]);X=sm.add_constant(x,has_constant='add')
 if np.linalg.matrix_rank(X)<X.shape[1] or np.std(v)==0:return {'status':'singular or constant','n':n},[]
 fit=sm.OLS(v,X).fit();hc=fit.get_robustcov_results(cov_type='HC3',use_t=True);inf=fit.get_influence();cook=inf.cooks_distance[0]
 res={'status':'ok','n':n,'r2':fit.rsquared,'adjusted_r2':fit.rsquared_adj,'F_OLS':fit.fvalue,'F_p_OLS':fit.f_pvalue,'df_model':fit.df_model,'df_residual':fit.df_resid,'coefficients':[]}
 for j,k in enumerate(['Intercept']+p):
  res['coefficients'].append({'variable':k,'B':fit.params[j],'beta':None if j==0 else fit.params[j]*np.std(x[:,j-1])/np.std(v),'OLS':{'SE':fit.bse[j],'t':fit.tvalues[j],'p':fit.pvalues[j],'CI95':fit.conf_int()[j]},'HC3':{'SE':hc.bse[j],'t':hc.tvalues[j],'p':hc.pvalues[j],'CI95':hc.conf_int()[j]},'VIF':None if j==0 else variance_inflation_factor(X,j)})
 res['cook_flag_count']=int(sum(cook>4/n))
 for coef in res['coefficients']:
  vif=coef['VIF'];coef['tolerance']=1/vif if vif is not None and math.isfinite(vif) and vif>0 else None
 try:
  lm,lmp,fstat,fp=het_breuschpagan(fit.resid,X)
  res['diagnostics']={'breusch_pagan_LM':lm,'breusch_pagan_p':lmp,'durbin_watson':durbin_watson(fit.resid),'shapiro_W':shapiro(fit.resid).statistic if n>=3 and np.std(fit.resid)>0 else None,'shapiro_p':shapiro(fit.resid).pvalue if n>=3 and np.std(fit.resid)>0 else None,'residual_quantiles':np.quantile(fit.resid,[0,.25,.5,.75,1]),'max_leverage':np.max(inf.hat_matrix_diag)}
 except (ValueError,ZeroDivisionError):res['diagnostics']={'status':'unavailable'}
 return finite(res),[r for r,vv in zip(rows,cook) if vv<=4/n]

def analyze(s,rows):
 g=groups(s);p=s.get('predictors',[]);y=s.get('outcome');sc=[score(s,a) for a in rows];rel=[score(s,a,True) for a in rows];desc={};alpha={};freq={};missing={};item_desc={}
 for q in s['questions']:
  k=q['id'];counts=Counter(a[k] for a in rows);missing[k]={str(m):{'n':counts[m],'pct':100*counts[m]/len(rows) if rows else None} for m in q.get('missing',[])}
  if q['kind']=='category':freq[k]={str(c):v for c,v in sorted(counts.items())}
  else:
   vals=[a[k] for a in rows if a[k] not in q.get('missing',[])]
   item_desc[k]={'n':len(vals),'missing_n':len(rows)-len(vals),'mean':np.mean(vals) if vals else None,'sd':np.std(vals,ddof=1) if len(vals)>1 else None,'min':min(vals,default=None),'max':max(vals,default=None),'distribution':{str(o['code']):counts[o['code']] for o in q['options']}}
 for k,qs in g.items():
  v=[r[k] for r in sc if r[k] is not None];desc[k]={'min':min(v,default=None),'max':max(v,default=None),'n':len(v),'mean':np.mean(v) if v else None,'sd':np.std(v,ddof=1) if len(v)>1 else None}
  a=np.array([[r[q['id']] for q in qs] for r in rows if all(r[q['id']] not in q.get('missing',[]) for q in qs)])
  val=None
  if len(a)>1 and len(qs)>1 and np.var(a.sum(axis=1),ddof=1)>0:val=len(qs)/(len(qs)-1)*(1-np.var(a,axis=0,ddof=1).sum()/np.var(a.sum(axis=1),ddof=1))
  alpha[k]={'n':len(a),'alpha':val}
 cor=[]
 for i,k in enumerate(g):
  for l in list(g)[i+1:]:
   pair=[(r[k],r[l]) for r in sc if r[k] is not None and r[l] is not None];rval=pval=None
   if len(pair)>2:
    a,b=zip(*pair)
    if np.std(a)>0 and np.std(b)>0:rval,pval=pearsonr(a,b)
   cor.append(dict(x=k,y=l,n=len(pair),r=rval,p=pval))
 main,cook=model(sc,p,y) if y else ({'status':'no regression configured','n':0},[])
 items=[q for q in s['questions'] if q['kind']=='scale'];straight=[bool(items) and all(a[q['id']] not in q.get('missing',[]) for q in items) and len({a[q['id']] for q in items})==1 for a in rows]
 sens={}
 if y and p:
  sens={'allow_one_missing':model(rel,p,y)[0],'exclude_straight':model([r for r,f in zip(sc,straight) if not f],p,y)[0],'exclude_cook':model(cook,p,y)[0] if main['status']=='ok' else {'status':'not available'}}
 flags=[derived(s,a) for a in rows]
 quality={r['flag_var']:{'count':sum(f[r['flag_var']]==1 for f in flags),'sysmis':sum(f[r['flag_var']] is None for f in flags)} for r in s.get('rules',[])}
 decisions=[]
 for coef in main.get('coefficients',[])[1:]:
  support={m:coef['B']>0 and coef[m]['p'] is not None and coef[m]['p']<.05 for m in ('OLS','HC3')}
  decisions.append(dict(variable=coef['variable'],support=support,primary='PENDING_ADVISOR',rule='B>0 and p<.05 (two-sided) using locked SE set',robustness='ROBUST' if support['OLS']==support['HC3'] else 'NOT_ROBUST_TO_SE_METHOD'))
 explore={}
 for name,mod in [('main',main),*sens.items()]:
  diagnostics=mod.get('diagnostics',{})
  diagnostics.pop('durbin_watson',None)
  for label,keys in [('breusch_pagan',['breusch_pagan_LM','breusch_pagan_p']),('shapiro_wilk',['shapiro_W','shapiro_p'])]:
   explore.setdefault(label,{})[name]={k:diagnostics.pop(k) for k in keys if k in diagnostics}
  mod['F_note']='OLS F, not HC3-adjusted'
 suppressed={q['id']:{str(o['code']):sum(a[q['id']]==o['code'] for a in rows) for o in q['options']} for q in s['questions'] if q['kind']=='category'}
 for k,counts in suppressed.items():
  if any(n<5 for n in counts.values()):suppressed[k]=dict.fromkeys(counts)
 breakdown={}
 comparison={}
 spec=s.get('reporting',{})
 field=spec.get('missing_group')
 def protect(counts):
  return dict.fromkeys(counts) if any(0<v<5 for v in counts.values()) else counts
 if field:
  for code in sorted({a[field] for a in rows}):
   subset=[a for a in rows if a[field]==code]
   block={}
   for q in s['questions']:
    k=q['id']; counts={str(m):sum(a[k]==m for a in subset) for m in q.get('missing',[])}
    counts['observed']=len(subset)-sum(counts.values())
    safe=protect(counts) if len(subset)>=5 else dict.fromkeys(counts)
    block[k]={key:{'n':n,'pct':100*n/len(subset) if n is not None else None} for key,n in safe.items()}
   breakdown[str(code)]=block
 for included in (True,False):
  sample=[(a,r) for a,r in zip(rows,sc) if all(r.get(k) is not None for k in p+[y])==included]
  block={}
  for k in spec.get('comparison_fields',[]):
   counts=dict(Counter(str(a[k]) for a,r in sample))
   block[k]=protect(counts)
  vals=[r[y] for a,r in sample if r.get(y) is not None]
  block['outcome_mean']=np.mean(vals) if len(vals)>=5 else None
  comparison[str(included)]=block
 return finite(dict(n=len(rows),quality_flags=quality,hypothesis_decisions=decisions,exploratory_not_in_sap=explore,suppressed_cells=suppressed,missing_by_group=breakdown,included_vs_excluded=comparison,descriptive=desc,item_descriptive=item_desc,alpha=alpha,frequency=freq,missing=missing,correlation=cor,regression=main,sensitivity=sens,straight_count=sum(straight)))
