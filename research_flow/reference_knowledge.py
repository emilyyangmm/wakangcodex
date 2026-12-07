"""Bounded exact local excerpts; reference prose never becomes executable policy."""
import hashlib,re
from .store import encode
from .knowledge import _snapshot

SOURCES=(('foundation/alpha_types.md','PLATFORM_REFERENCE'),
 ('foundation/channels.py','PLATFORM_REFERENCE'),('foundation/gates.py','PLATFORM_REFERENCE'),
 ('foundation/type_matrix.md','PLATFORM_REFERENCE'),('foundation/operators.md','PLATFORM_REFERENCE'),
 ('foundation/settings_matrix.md','PLATFORM_REFERENCE'),('foundation/field_selection.md','REFERENCE_EXPERIENCE'),
 ('foundation/lessons.md','REFERENCE_EXPERIENCE'),('foundation/templates.md','REFERENCE_EXPERIENCE'),
 ('foundation/own_templates.md','REFERENCE_EXPERIENCE'),('foundation/official_machine.md','REFERENCE_EXPERIENCE'),
 ('foundation/aegis_workflow_lessons.md','REFERENCE_EXPERIENCE'),
 ('总纲.md','REFERENCE_EXPERIENCE'))
LIMITS='资料为本地历史参考，未实时核验；平台当前返回与用户当前要求优先。经验中的不用/禁用不是用户禁令，不自动排除算子或字段；局部案例不是普适规律。未附原文不算已读；完整来源快照可追溯。'

def _blocks(text):
 lines=text.splitlines(keepends=True);heading='';start=0;buffer=[]
 for n,line in enumerate(lines,1):
  if line.lstrip().startswith('#'):heading=line.strip()
  if line.strip():
   if not buffer:start=n
   buffer.append(line)
  elif buffer:
   yield start,n-1,heading,''.join(buffer).rstrip('\r\n');buffer=[]
 if buffer:yield start,len(lines),heading,''.join(buffer).rstrip('\r\n')

def attach(s,context,payload,expr='',budget=32000,max_bytes=4500):
 """Fill only available bytes; retain every existing rule and disclose omissions."""
 terms=set(re.findall(r'[A-Za-z_][A-Za-z_0-9]*',expr+' '+str(payload.get('field',''))+' '+str(payload.get('dataset',''))))
 terms.update(str(v) for v in (payload.get('settings') or {}).values() if isinstance(v,str))
 sources=[];candidates=[]
 for order,(name,kind) in enumerate(SOURCES):
  path=s.root/name
  if not path.exists():continue
  text=path.read_text(encoding='utf-8');sha=hashlib.sha256(path.read_bytes()).hexdigest()
  sources.append((path,text,sha,kind))
  for first,last,heading,body in _blocks(text):
   if name=='总纲.md' and not (heading.startswith('## 6.') or heading.startswith('## 3.')):continue
   # Code constants remain historical source text, never imported as current gates.
   blocks=[(first,last,body)] if len(body.encode())<1600 else [(first+i,first+i,l) for i,l in enumerate(body.splitlines()) if l.strip() and len(l.encode())<1300]
   for begin,end,value in blocks:
    if len(value.encode())<25:continue
    score=sum(4 for t in terms if re.search(r'(?<![A-Za-z_0-9])'+re.escape(t)+r'(?![A-Za-z_0-9])',value,re.I))
    if kind=='PLATFORM_REFERENCE':score+=2
    if name.endswith('alpha_types.md') and ('RA / ATOM' in value or '| **RA**' in value or '| **ATOM**' in value or '| **PPAC**' in value or '| **SA**' in value):score+=50
    candidates.append((score,order,begin,end,heading,value,path,sha,kind))
 candidates.sort(key=lambda x:(-x[0],x[1],x[2]))
 # Round-robin sources so one long operator catalogue cannot consume the entire pack.
 selected=[];seen=set();remaining=list(candidates)
 while remaining:
  batch=[];rest=[];round_seen=set()
  for c in remaining:
   if c[6] not in round_seen:batch.append(c);round_seen.add(c[6])
   else:rest.append(c)
  selected.extend(batch);remaining=rest
 pack={'version':'local-reference-v1','live_verified':False,'limits':LIMITS,'excerpts':[],
       'status':'NO_LOCAL_REFERENCE' if not sources else 'SELECTED_EXCERPTS','omitted_blocks':len(candidates)}
 context['local_knowledge']=pack
 if len(encode(context).encode())>budget:
  context.pop('local_knowledge');return {'status':'NO_CONTEXT_ROOM','omitted_blocks':len(candidates)}
 snapshots={}
 for _,_,begin,end,heading,value,path,sha,kind in selected:
  identity=(str(path),begin,end)
  if identity in seen:continue
  seen.add(identity)
  item={'path':str(path),'sha256':sha,'lines':[begin,end],'heading':heading,'kind':kind,'text':value,
        'source_evidence':'0'*64}
  pack['excerpts'].append(item)
  if len(encode(pack).encode())>max_bytes or len(encode(context).encode())>budget:
   pack['excerpts'].pop();continue
  if path not in snapshots:
   text=next(t for p,t,_,_ in sources if p==path)
   snapshots[path]=_snapshot(s,path,{'text':text,'sha256':sha,'classification':kind,'mtime':path.stat().st_mtime,'live_verified':False})
  item['source_evidence']=snapshots[path]
 pack['omitted_blocks']=len(candidates)-len(pack['excerpts'])
 if pack['excerpts']:pack['status']='SELECTED_EXCERPTS'
 elif sources:pack['status']='BUDGET_LIMITED'
 return pack
