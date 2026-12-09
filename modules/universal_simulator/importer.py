"""Review-only document extraction. Does not infer scoring, constructs or missing codes."""
import hashlib
import base64, binascii, io, re, zipfile
from pathlib import Path
import fitz
from docx import Document
MAX_BYTES=8*1024*1024
ID=re.compile(r'^([A-Za-z][A-Za-z0-9_]*\d+)\s*[.:)\-]?\s*(.*)$')
def extract_preview(name,encoded):
 if not isinstance(name,str) or not isinstance(encoded,str) or len(encoded)>MAX_BYTES*4//3+8:raise ValueError('File exceeds 8 MB or invalid input')
 try: data=base64.b64decode(encoded,validate=True)
 except (ValueError,binascii.Error):raise ValueError('Invalid base64 file')
 if not data or len(data)>MAX_BYTES:raise ValueError('File exceeds 8 MB or empty')
 ext=Path(name).suffix.lower(); blocks=[]; candidates=[]; warnings=[]
 def add(k,t,loc,opts=None,special=None):
  if t.strip():candidates.append({'id':k,'text':t.strip(),'location':loc,'option_labels':opts or [],'special_labels':special or []})
 if ext=='.docx':
  try:
   with zipfile.ZipFile(io.BytesIO(data)) as z:
    if len(z.infolist())>1000 or sum(x.file_size for x in z.infolist())>64*1024*1024:raise ValueError('DOCX archive too large')
    if 'word/document.xml' not in z.namelist():raise ValueError('Invalid DOCX')
   d=Document(io.BytesIO(data))
  except Exception as e:raise ValueError('Cannot read DOCX: '+str(e)[:160]) from None
  from docx.table import Table
  paragraph_number=table_number=0
  for element in d.iter_inner_content():
   if not isinstance(element,Table):
    paragraph_number+=1
    loc=f'Paragraph {paragraph_number}'; text=element.text.strip()
    if text:blocks.append(f'{loc}: {text}')
    m=ID.fullmatch(text)
    if m and m[2]:add(m[1],m[2],loc)
    continue
   table_number+=1
   i,t=table_number,element
   if not t.rows:continue
   header=[c.text.strip() for c in t.rows[0].cells]
   for j,row in enumerate(t.rows[1:],2):
    cells=[c.text.strip() for c in row.cells];loc=f'Table {i}, row {j}';blocks.append(loc+': '+' | '.join(cells))
    if not cells:continue
    m=ID.fullmatch(cells[0]);
    if not m:continue
    k,txt=m.groups()
    if txt and len(cells)==2:
     opts=[x.strip() for x in re.split(r'[□☐]',cells[1]) if x.strip()] if re.search(r'[□☐]',cells[1]) else []
     add(k,txt,loc,opts)
    elif not txt and len(cells)>=2:
     opts=[x for x in header[2:] if re.fullmatch(r'\d+',x)];special=[x for x in header[2:] if x and not re.fullmatch(r'\d+',x)]
     add(k,cells[1],loc,opts,special)
    else:add(k,txt,loc)
 elif ext=='.pdf':
  try:
   with fitz.open(stream=data,filetype='pdf') as d:
    if d.needs_pass or len(d)>100:raise ValueError('Encrypted or over 100 pages')
    for i,p in enumerate(d,1):
     t=p.get_text(sort=True);blocks.append(f'Page {i}:\n'+t)
     if not t.strip():warnings.append(f'Page {i}: no text layer; OCR not performed')
     for j,line in enumerate(t.splitlines(),1):
      m=ID.fullmatch(line.strip())
      if m and m[2]:add(m[1],m[2],f'Page {i}, line {j}')
  except Exception as e:raise ValueError('Cannot read PDF: '+str(e)[:160]) from None
  warnings.append('PDF text order and tables require manual review; no automatic option or scale mapping.')
 else:raise ValueError('Only .docx and .pdf supported')
 ids=[c['id'] for c in candidates]
 if len(ids)!=len(set(ids)):warnings.append('Duplicate question IDs require correction before saving.')
 warnings.append('Review original document. Codes, options, constructs, missing rules and consent text are not inferred. No project was saved.')
 if not candidates:warnings.append('No explicit question IDs detected; use extracted text and Form Builder manually.')
 return {'source_sha256':hashlib.sha256(data).hexdigest(),'filename':Path(name).name,'source_text':'\n\n'.join(blocks)[:120000],'candidates':candidates[:200],'warnings':warnings,'truncated':len(candidates)>200 or sum(map(len,blocks))>120000}
