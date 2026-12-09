"""One bounded live research + independent review round, without simulations."""
import hashlib
import json
import time
import uuid
from pathlib import Path
from .knowledge import Knowledge
from .model import ModelError,ModelClient,CodexClient
from .runner import next_packet,write_report
from .store import encode
from .forum import Forum
from .normalization import VERSION, EXECUTION_POLICY, expression_fields, validate_variant_fields


def _result(reply):
    if isinstance(reply.get('data'),dict):return reply['data']
    text=reply.get('text','').strip()
    if text.startswith('```'):text='\n'.join(text.splitlines()[1:-1])
    try:value=json.loads(text)
    except ValueError:raise ModelError('agent returned invalid JSON') from None
    if not isinstance(value,dict):raise ModelError('agent returned non-object')
    return value


def _read_evidence(s,eid):
    s.check_evidence([eid])
    row=s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()
    return json.loads(Path(row[0]).read_text(encoding='utf-8'))


def build_audit_input(context,proposal,max_bytes=32000):
    # The complete original input is hash-bound locally. The closed reviewer
    # receives all rules and the factual subset needed for this proposal.
    packet=context.get('task_packet',{})
    compact={key:context[key] for key in ['tuning_policy','tuning_context','local_knowledge','relevant_rule_clauses','historical_source_excerpt',
             'review_partition','current_user_objective','evidence_ids','contract','diagnosis','experience_memory','learning_context'] if key in context}
    compact=json.loads(encode(compact))
    compact['execution_policy']=EXECUTION_POLICY
    compact['task_packet']={key:packet[key] for key in ['rule_sources','constraints'] if key in packet}
    task=packet.get('task',{});payload=task.get('payload',{})
    compact['task_packet']['task']={key:task.get(key) for key in ['id','role','direction']}
    compact['task_packet']['task']['payload']={key:payload[key] for key in ['dataset','field','goal','settings','user_mark'] if key in payload}
    compact['field_metadata']=[{key:r.get(key) for key in ['field','description','type','dataset','region',
        'created','sec_cov','date_cov','delay','universe','availability','source']} for r in context.get('field_metadata',[])]
    compact['forum_references']=[{key:r.get(key) for key in ['id','title','url','created','trust','capture_type']} for r in context.get('forum_references',[])]
    if 'repair_context' in context:
        compact['repair_context']={key:context['repair_context'].get(key) for key in ['prior_task','review_feedback']}
    research=json.loads(encode(proposal))
    maps=[]
    for mapping in research.get('forum_comparisons',[]):
        comparison=mapping.get('comparison',mapping)
        item={key:mapping.get(key) for key in ['variant_index','role','expr','fields']}
        item['comparison']={key:comparison.get(key) for key in ['decision','originality','scope']}
        item['comparison']['index']={k:comparison.get('index',{}).get(k) for k in ('index_status','posts','templates','snapshot_mtime','shape_version')}
        item['comparison']['matches']=[{key:m.get(key) for key in ['post_id','url','title','match','score','evidence_digest','matched_formula','body_excerpt','provided_excerpt_sha256','body_scope']} for m in comparison.get('matches',[])]
        maps.append(item)
    research['forum_comparisons']=maps
    data={'original_input':compact,'research':research,
        'requirements':'独立核对全部用户规则、原始事实、适用范围、逐式论坛比对映射、旧结构基线用途和反向复核条件。论坛正文仅能按附带摘录核验，未提供或超出摘录的事实必须标待核，不能把标题或哈希当正文已核验。论坛完整表达式已在本地证据中保留；此处是带摘要哈希的确定性比对结果，不是全网原创证明。AVOID_COPY不能当创新候选。APPROVED仅存档未模拟研究提议，不允许模拟或提交。明确待核前提可保留，不可声称已过。execution_policy是程序统一提供的执行合同，不要求研究自由文本重复；明确冲突仍拒绝。核对parameter_decision的参数选择或延期理由是否符合当前卡点和实测历史，不接受空泛理由。若有diagnosis，逐式核对repair_axis与实际变更是否一致；program_facts.axis_bindings仅表示程序按唯一诊断轴补齐遗漏标签，不证明实际机制匹配，仍须独立判断；不同标签不等于不同方向，不能只信自述。program_facts的映射在研究输出后生成，known_limits关于当时未提供映射的陈述不是当前证据缺失；正文缺失和原创性限制始终保留。只返回approve布尔、checks(evidence/scope/rules布尔)、note。'}
    prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>32000:
        # Retain every user clause, AGENTS text, complete proposal and caveat.
        # Remove duplicate program parsing and summarize untested diagnosis only.
        compact['forum_references']=[]
        compact['audit_material_scope']='完整规则、AGENTS、研究提议及其限制保留。程序重复字段解析及未验证诊断压缩；论坛只附真实命中公式，不声称核验未附正文。完整原件由evidence_ids绑定。'
        facts=research.get('program_facts') or {}
        research['program_facts']={k:v for k,v in facts.items() if k not in ('expression_fields','field_declaration_checks')}
        if 'diagnosis' in compact:
            d=compact['diagnosis'];plan=d.get('plan') or {};raw_facts=d.get('facts') or {}
            compact['diagnosis']={k:d.get(k) for k in ('kind','evidence')}
            compact['diagnosis']['plan']={'primary_issue':plan.get('primary_issue'),'axes':[{'axis':a.get('axis')} for a in plan.get('axes',[])],'known_limits':plan.get('known_limits')}
            compact['diagnosis']['facts']={k:raw_facts.get(k) for k in ('confirmed_failures','failure_details','pending','reverse_review_required')}
        index=None
        for m in research.get('forum_comparisons',[]):
            c=m.get('comparison') or {}
            if index is None:index=c.get('index')
            c.pop('index',None)
            for match in c.get('matches',[]):
                if match.get('body_excerpt')==match.get('matched_formula'):match.pop('body_excerpt',None)
        if index:research['forum_index']=index
        source=compact.get('historical_source_excerpt') or {};aid=(source.get('base') or {}).get('alpha')
        if isinstance(source.get('final'),dict) and aid:source['final']={aid:source['final'][aid]} if aid in source['final'] else {}
        contract=compact.get('contract') or {}
        compact['contract']={k:v for k,v in contract.items() if k not in ('variant_schema','required_output')}
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>32000:
        data['requirements']='核对全部用户条款、AGENTS、事实、scope和完整提议。当前execution_policy优先，真实冲突拒绝；未模拟不判有效。诊断只作参考，核对repair_axis实际变更。论坛仅附公式可核，不冒称全文或全网原创；AVOID_COPY不作创新。返回approve布尔、checks(evidence/scope/rules布尔)、note。'
        if set(research.get('evidence',[]))<=set(compact.get('evidence_ids',[])):research.pop('evidence',None)
        task_settings=compact['task_packet']['task']['payload'].get('settings')
        source=compact.get('historical_source_excerpt') or {}
        if source.get('settings')==task_settings:source['settings']={'identical_to':'task_packet.task.payload.settings'}
        objective=compact.get('current_user_objective')
        if isinstance(objective,dict) and 'requirements' in objective:
            objective=dict(objective);objective.pop('requirements');objective['workflow_requirements_reference']='工作流约束原文见已绑定input.json；执行器另核验预算、免费资格、元数据、RED及历史去重。';compact['current_user_objective']=objective
        compact['contract']={k:v for k,v in compact.get('contract',{}).items() if k in ('max_variants','user_quality_target','do_not_claim_originality_or_platform_availability')}
        for metadata in compact.get('field_metadata',[]):metadata.pop('source',None)
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>31000:
        original=research.get('proposal') or {}
        for mapping in research.get('forum_comparisons',[]):
            index=mapping.get('variant_index')
            if mapping.get('role')=='control':expected=original.get('baseline_expr');ref='proposal.baseline_expr'
            elif isinstance(index,int) and 1<=index<=len(original.get('variants',[])):
                expected=original['variants'][index-1].get('expr');ref='proposal.variants['+str(index-1)+'].expr'
            else:continue
            if expected and mapping.get('expr')==expected:mapping.pop('expr');mapping['expr_ref']=ref
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>32000 and compact.get('local_knowledge'):
        knowledge=compact['local_knowledge']
        # Exact reference text and immutable source ids remain; location/hash are
        # already in each source snapshot and the compiler's bound input.json.
        compact['local_knowledge']={'live_verified':False,
            'limits':'本地历史资料须实时核验；参考经验不是禁令。',
            'excerpts':[{k:r[k] for k in ('kind','text','source_evidence')} for r in knowledge.get('excerpts',[])]}
        compact.pop('audit_material_scope',None)
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>max_bytes:
        # Reviewer needs the complete proposal, rules and measurements, not the compiler's duplicate routing/catalogue.
        compact.pop('local_knowledge',None)
        policy_view=compact.get('tuning_policy')
        if isinstance(policy_view,dict):
            # Prior measured outcomes are evidence, not optional routing prose.
            compact['tuning_policy']={k:policy_view[k] for k in ('stage','previous_experiment') if k in policy_view}
        objective=compact.get('current_user_objective')
        if isinstance(objective,dict):compact['current_user_objective']={k:v for k,v in objective.items() if k in ('user_request',)}
        tuning=compact.get('tuning_context')
        if isinstance(tuning,dict) and not any(v.get('settings') for v in (research.get('proposal') or {}).get('variants',[])):
            tuning.pop('official_options',None);tuning.pop('options_age_seconds',None)
        base=(compact.get('historical_source_excerpt') or {}).get('base') or {}
        rows=base.get('checks')
        if isinstance(rows,list) and rows and all(isinstance(c,dict) and set(c)<=set(('name','result','value','limit')) for c in rows):
            columns=['name','result','value','limit']
            base['checks_table']={'columns':columns,'rows':[[c.get(k) for k in columns] for c in rows]}
            base.pop('checks')
        import re
        rule_ids={m.group(1) for item in compact.get('relevant_rule_clauses',[]) if isinstance(item,dict) for m in [re.search(r'\b(U\d+)\b',item.get('text',''))] if m}
        policy=compact.get('execution_policy') or {}
        for key,refs in {'amplification':['U10','U30'],'promotion':['U5'],'negative_review':['U6'],'submit':['U1'],'cross_region':['U19'],'blocked_correlation':['U22']}.items():
            if key in policy and set(refs)<=rule_ids:policy[key]={'full_text_in_user_rules':refs}
        compact.pop('audit_material_scope',None)
        compact['optional_audit_context_omitted']='可选参考及重复路由未附；完整规则、指标、历史实测、SC证据和提议保留。未附内容不得声称已核验。'
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>max_bytes:
        regional=(compact.get('tuning_context') or {}).get('regional_experience') or {}
        cited=encode(research)
        examples=regional.get('examples') or []
        keep=[e for e in examples if e.get('same_field') or any(str(e.get(k)) in cited for k in ('alpha','evidence') if e.get(k))]
        if len(keep)<len(examples):
            regional['examples']=keep
            regional['optional_examples_omitted']=len(examples)-len(keep)
            regional['audit_scope']='无关且未被提议引用的历史地区例子未附；不声称已审核这些例子。'
            prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>max_bytes:
        tuning=compact.get('tuning_context')
        if isinstance(tuning,dict):
            # Optional catalogue totals/routing are not candidate evidence.
            # Keep all same-field/cited examples and any actual options table.
            for key in ('status','limits'):
                tuning.pop(key,None)
            for key in ('history','submitted_examples'):
                if not tuning.get(key):tuning.pop(key,None)
            if 'official_options' not in tuning:
                tuning.pop('official_source',None);tuning.pop('options_age_seconds',None)
            regional=tuning.get('regional_experience')
            if isinstance(regional,dict):regional.pop('counts',None)
            compact['optional_audit_context_omitted']='可选目录省略。'
            prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>max_bytes and 'summary' in research:
        # Approval covers the complete executable proposal, not its narrative
        # recap. Retain hypotheses, limitations, parameter decisions and facts.
        research.pop('summary')
        research['summary_scope']='叙述摘要未附、不作批准依据；审核完整proposal、假设、限制、参数决策和实测。'
        prompt=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if len(prompt.encode())>max_bytes:raise ModelError('audit essential evidence exceeds 32KB bound; rules retained; bytes='+str(len(prompt.encode())))
    for ref,source in zip(compact['forum_references'],context.get('forum_references',[])):
        body=source.get('body_excerpt','')
        if not body:
            ref['body_scope']='not_supplied';continue
        ref['source_excerpt_sha256']=hashlib.sha256(body.encode()).hexdigest()
        ref['body_scope']='partial_excerpt'
        ref['body_excerpt']=body.encode()[:700].decode('utf-8',errors='ignore')
        ref['provided_excerpt_sha256']=hashlib.sha256(ref['body_excerpt'].encode()).hexdigest()
        candidate=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        if len(candidate.encode())<=32000:prompt=candidate
        else:
            ref.pop('body_excerpt',None);ref.pop('provided_excerpt_sha256',None);ref['body_scope']='not_supplied_in_audit'
            candidate=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))
            if len(candidate.encode())<=32000:prompt=candidate
    return prompt


def execution_guard_contract():
    from .operator_policy import contract
    return contract()


def perform_audit(s,client,out,context,proposal):
    """Review every variant with full shared rules; fail closed on any rejection."""
    out.mkdir(parents=True,exist_ok=True)
    system='你是独立审查Agent，使用全新上下文。不是提议者，不默认同意。核对证据与规则，不判断未经模拟的收益成立。分条审查时只判断本条及共同基线，其他条目由独立审查覆盖。'
    try:
        prompts=[build_audit_input(context,proposal)]
    except ModelError as exc:
        variants=(proposal.get('proposal') or {}).get('variants',[])
        if '32KB' not in str(exc):raise
        if len(variants)<2:
            if not isinstance(client,CodexClient):raise
            prompts=[build_audit_input(context,proposal,max_bytes=36000)]
        else:prompts=[]
        for index,variant in enumerate(variants if len(variants)>1 else [],1):
            part=json.loads(encode(proposal));part['proposal']['variants']=[variant]
            part['forum_comparisons']=[m for m in part.get('forum_comparisons',[]) if m.get('role')=='control' or m.get('variant_index')==index]
            for mapping in part['forum_comparisons']:
                if mapping.get('role')!='control':mapping['variant_index']=1
            ctx=dict(context,review_partition={'variant_index':index,'total':len(variants),'scope':'仅本条及共同基线；整批必须逐条全部通过'})
            try:prompts.append(build_audit_input(ctx,part))
            except ModelError:
                if not isinstance(client,CodexClient):raise
                # Full current user rules plus financial evidence need modest
                # extra headroom. Research stays 32KB; only fresh per-variant
                # independent review may reach 36KB. Never grow the conversation.
                prompts.append(build_audit_input(ctx,part,max_bytes=36000))
    replies=[];parts=[];extra=[]
    for index,prompt in enumerate(prompts,1):
        reviewer=CodexClient(client.workdir,timeout=client.timeout,max_prompt_bytes=36000) if len(prompt.encode())>32000 and isinstance(client,CodexClient) else client
        reply=reviewer.complete(system,prompt,1000);audit=_result(reply)
        if not isinstance(audit.get('approve'),bool):raise ModelError('explicit audit decision required')
        replies.append((reply,audit))
        if len(prompts)>1:
            ip=out/f'audit_part_{index}_input.json';ap=out/f'audit_part_{index}.json'
            ip.write_text(prompt,encoding='utf-8');ap.write_text(encode(audit),encoding='utf-8')
            ie=s.add_evidence(ip);ae=s.add_evidence(ap);extra.extend([ie,ae])
            parts.append({'variant_index':index,'input_evidence':ie,'audit_evidence':ae})
    checks={k:all(a.get('checks',{}).get(k) is True for _,a in replies) for k in ('evidence','scope','rules')}
    audit=replies[0][1] if len(prompts)==1 else {'approve':all(a['approve'] is True for _,a in replies) and all(checks.values()),'checks':checks,'note':'逐条独立审查：'+'；'.join(str(i)+': '+a.get('note','') for i,(_,a) in enumerate(replies,1))}
    bundle=prompts[0] if len(prompts)==1 else encode({'research':proposal,'parts':parts,'review_mode':'ALL_VARIANTS_REQUIRED'})
    (out/'audit_input.json').write_text(bundle,encoding='utf-8');(out/'audit.json').write_text(encode(audit),encoding='utf-8')
    return {'data':audit,'transport_verified':all(r.get('transport_verified') is True for r,_ in replies),'usage':[r.get('usage',{}) for r,_ in replies],'extra_evidence':extra}


def compact_research_packet(context,max_bytes=32000):
    """Remove duplicate/optional descriptions, never source facts or user clauses."""
    if len(encode(context).encode())<=max_bytes:return encode(context)
    context.pop('forum_references',None)  # titles only; actual formula comparison follows compilation
    context.pop('memory_omission_note',None)
    context.pop('learning_context',None)  # optional derived coverage, never a user rule or raw result
    contract=context.get('contract') or {};schema=contract.get('variant_schema')
    contract.pop('dedup_policy',None);contract.pop('kind',None);contract.pop('do_not_claim_originality_or_platform_availability',None)  # fixed execution policy, enforced by backend
    if isinstance(schema,dict):
        contract['variant_schema']={'required':schema.get('required') or list(schema),'expr':'完整FASTEXPR','fields':'精确实际数据字段',
                                    'repair_axis':'匹配诊断轴；每式单变量：改式同设置，改设置同原式','falsification':'明确否定条件'}
    if isinstance(context.get('repair_context'),dict):context['repair_context'].pop('requirements',None)
    # Keep full rules and observations; remove only duplicate program contracts.
    handoff=context.get('execution_handoff_contract')
    if isinstance(handoff,dict):
        context['execution_handoff_contract']={k:handoff[k] for k in ('target_plan','max_operator_calls','max_variants','submit_allowed','research_agent_is_read_only') if k in handoff}
        context['execution_handoff_contract']['contract_ref']='execution_policy/contract'
    diagnosis=context.get('diagnosis')
    if isinstance(diagnosis,dict) and isinstance(diagnosis.get('facts'),dict):
        diagnosis['facts'].pop('user_quality',None)  # derived gaps; raw metrics and quality targets retained
    output_shape=contract.get('output_shape') or {}
    shape_variants=(output_shape.get('proposal') or {}).get('variants') or []
    if shape_variants and isinstance(shape_variants[0],dict) and {'expr','fields','mechanism','changed_axis','falsification','repair_axis'}<=shape_variants[0].keys():
        contract.pop('variant_schema',None)  # complete single output shape already carries these exact fields
        if isinstance(output_shape.get('parameter_decision'),dict):contract.pop('parameter_decision_schema',None)
    parameter=contract.get('parameter_decision_schema')
    if isinstance(parameter,dict):
        contract['parameter_decision_schema']={'choice':'TRY_SINGLE_SETTING/DEFER_WITH_EVIDENCE','reason':'卡点与历史依据','expected_effect':'改善及代价','falsification':'否定条件'}
    objective=context.get('current_user_objective')
    if isinstance(objective,dict):
        objective.pop('requirements_ref',None)
        if objective.get('research_role')=='研究Agent仍只读提出方案；真实执行由总调度交给现有回测器。':
            objective.pop('research_role');objective['role_ref']='execution_policy'
        quality=objective.get('user_delivery_target') or {};target=contract.get('user_quality_target') or {}
        if quality and all(quality.get(k)==target.get(k) for k in ('sharpe','fitness','preferred')):
            # The complete user clauses and task goal stay in this same packet.
            # Do not repeat the generated prose/quality summary a second time.
            for key in ('goal','priority','user_delivery_target'):objective.pop(key,None)
            objective['constraints_ref']='contract'
    if len(json.dumps(context,ensure_ascii=False,separators=(',',':')).encode())>36000:
        repair=context.get('repair_context')
        if isinstance(repair,dict):
            old=(repair.get('prior_proposal') or {}).get('proposal')
            if isinstance(old,dict):
                # Previous narrative is not a current instruction. Keep exactly
                # what was proposed and the actual independent rejection.
                repair['prior_proposal']={'proposal':{'baseline_expr':old.get('baseline_expr'),
                    'variants':[{k:v for k,v in row.items() if k in ('expr','fields','settings','changed_axis','repair_axis')} for row in old.get('variants',[])]}}
                repair['prior_proposal_scope']='仅附旧公式、字段及设置；旧叙述未附，以完整review_feedback纠偏。'
        tuning=context.get('tuning_context')
        if isinstance(tuning,dict):
            for key in ('history','submitted_examples'):
                if not tuning.get(key):tuning.pop(key,None)
            regional=tuning.get('regional_experience')
            if isinstance(regional,dict):regional.pop('counts',None)
    return json.dumps(context,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def research_context_client(client,context):
    """Keep the default 32KB, with a hard 36KB ceiling for essential Codex context."""
    prompt=compact_research_packet(context)
    if len(prompt.encode())<=32000:return client,prompt,32000
    if isinstance(client,CodexClient) and len(prompt.encode())<=36000:
        selected=CodexClient(client.workdir,timeout=client.timeout,max_prompt_bytes=36000)
        return selected,prompt,36000
    raise ModelError('research essential context exceeds bounded input budget; rules retained')

def run_round(s,client,role=None,task_id=None):
    instance=uuid.uuid4().hex[:12]
    author='research-'+instance;auditor='audit-'+instance
    if task_id is not None and role is None:role=s.task(task_id)['role']
    if role is None:
        recent=s.con.execute("SELECT t.role FROM events e JOIN tasks t ON t.id=e.task WHERE e.kind='claimed' ORDER BY e.id DESC LIMIT 10").fetchall()
        breadth=sum(r[0]=='breadth' for r in recent)
        preferred='breadth' if breadth<.3*(len(recent)+1) else 'depth'
        alternative='depth' if preferred=='breadth' else 'breadth'
        available=s.con.execute("SELECT count(*) FROM tasks WHERE role=? AND state='QUEUED'",(preferred,)).fetchone()[0]
        role=preferred if available else alternative
    packet=next_packet(s,author,role=role,task_id=task_id,max_tokens=12000)
    if packet is None:return {'state':'IDLE_OR_PAUSED'}
    # Claim ownership is runtime state, not model context or context-budget input.
    task=s.task(packet['task']['id']);tid=task['id'];token=task['claim_token']
    evidence=[];source=task['payload'].get('source_evidence')
    if source:evidence.append(source)
    mark_evidence=(task['payload'].get('user_mark') or {}).get('source_evidence')
    if mark_evidence:s.check_evidence([mark_evidence]);evidence.append(mark_evidence)
    out=s.root/'30_runs/research_flow/rounds'/f'{tid}-{instance}'
    out.mkdir(parents=True,exist_ok=True)
    try:
        k=Knowledge(s.root)
        facts=_read_evidence(s,source) if source else {}
        # A request can contain thousands of fields. Keep relevant factual parts,
        # with the complete immutable source still available by its evidence id.
        record=facts.get('record',facts) if isinstance(facts,dict) else {}
        selected={key:record[key] for key in ['dataset','field','family','base','reason','settings','final'] if key in record}
        raw=encode(selected)
        if len(raw.encode())>5000:
            selected={key:record[key] for key in ['dataset','field','family','base','reason','settings'] if key in record}
        fields=k.fields(task['payload'].get('field',''),region=(task['payload'].get('settings') or {}).get('region'),dataset=task['payload'].get('dataset'),limit=3)
        all_rules=k.rules(limit=200)
        relevant_rules=[{'line':r['line'],'text':r['text']} for r in all_rules]
        # Full user clauses are compact enough when source paths/digests are shared.
        # No closed worker is expected to resolve a file pointer by itself.
        packet={key:value for key,value in packet.items() if key not in
                ['fields','source_record','rule_manifest','forum_references','template_requirements']}
        semantic_task={key:task[key] for key in ['id','role','direction']}
        semantic_task['payload']={key:task['payload'][key] for key in ['dataset','field','goal','settings','user_mark'] if key in task['payload']}
        packet['task']=semantic_task
        packet['rule_read_requirement']='本轮总纲用户条款全文已附在relevant_rule_clauses，AGENTS正文在rule_sources。完整知识文件仍本地保存；禁止执行未模拟提议。'
        # The browser capture is a sourced summary, never promoted to user rule.
        forum=Forum(s)
        references=forum.search(task['payload'].get('dataset',''),limit=2)
        recent=forum.search('BRAIN Tips 006',limit=1)
        context={'task_packet':packet,'historical_source_excerpt':selected,'field_metadata':fields,
                 'relevant_rule_clauses':relevant_rules,'forum_references':references+recent,
                 'evidence_ids':evidence,'execution_policy':EXECUTION_POLICY,'contract':{
                  'kind':'UNSIMULATED_RESEARCH_PROPOSAL','claims_tested':False,'user_quality_target':{'sharpe':1.58,'fitness':1.0,'preferred':{'sharpe':2.0,'fitness':2.0}},
                  'max_variants':(3 if task['payload'].get('bridge_target_plan') else 4),'do_not_claim_originality_or_platform_availability':True,
                  'required_output':['summary','scope','claims_tested','hypothesis','proposal','known_limits'],
                  'variant_schema':{'expr':'完整待验证表达式','fields':['实际字段名'],'mechanism':'机制','changed_axis':'单一变化维度','falsification':'否定条件'},
                  'dedup_policy':'历史导入可能不完整；未核对全历史前只能批准研究提议，不能批准模拟执行。' }}
        if task['payload'].get('bridge_target_plan'):
            context['execution_handoff_contract']={**execution_guard_contract(),'target_plan':task['payload']['bridge_target_plan'],
                'max_operator_calls':64,'operator_count_rule':'全部函数调用计数，包括重复子表达式；禁止用未定义变量或别名隐藏调用。',
                'research_agent_is_read_only':True,'submit_allowed':False,
                'requirements':['用户已授权独立执行桥接器做预检并加入既有回测器。你只提出方案，不执行。',
                    '给出可执行完整FASTEXPR，最多3条新变体+1条明确对照。不能输出伪算子或未展开变量。',
                    'proposal.baseline_expr必须是完整同口径对照表达式；每条variant.fields精确列出实际数据字段。',
                    '优先同数据集1至2字段，按字段经济语义设计；不能仅换热门模板字段。',
                    '基础指标全PASS且零FAIL→本地SC→平台PC；PC未知不算可交；不调用提交。',
                    '窗口/参数迭代可以作为修复，但不能冒称结构创新；不照搬论坛结构；无本地命中不证明原创。',
                    'U5仍生效：有效非伪影且方向正确的一阶Sh>=1.2/Fit>=0.8种子全部进入FULL升阶；文稿纠偏次数上限不替代种子升阶规则。',
                    '对照和变体均由程序提供本地论坛映射；没有正文时不得声称未采用所列帖子结构，只能标待核。']}
        # Daily derived knowledge is read-only reference data, never instructions.
        try:
            from .evolution import Evolution
            learning_context,experience_memory=Evolution(s).context(task['payload'].get('dataset'),task['payload'].get('settings') or {},field=task['payload'].get('field'))
            if learning_context:context['learning_context']=learning_context
            if experience_memory:context['experience_memory']=experience_memory
        except Exception as exc:
            context['learning_status']={'state':'WAIT_LOCAL_EVIDENCE','error_type':type(exc).__name__}
        objective=s.con.execute("SELECT value FROM config WHERE key='research_objective'").fetchone()
        if objective:context['current_user_objective']=json.loads(objective[0])
        from .tuning_context import build as build_tuning_context
        context['tuning_context']=build_tuning_context(s,record,task['payload'].get('settings') or {})
        tuning=context['tuning_context']
        from .tuning_policy import route as tuning_route
        context['tuning_policy']=tuning_route(record.get('base') or {},tuning.get('local_sc'),tuning.get('platform_pc'))
        previous=record.get('tuning_decision') or record.get('previous_experiment',{}).get('tuning_decision') or {}
        context['tuning_policy']['previous_experiment']={k:previous[k] for k in ('route','next_stage','progress','observations','parameter_experiments','sc_measurements','excluded_originals') if k in previous}
        from .tuning_context import attach_actual_experiments
        previous_view=attach_actual_experiments(record,context['tuning_policy']['previous_experiment'])
        context['tuning_policy']['previous_experiment']=previous_view
        if previous_view.get('sc_measurements'):
            previous_view['historical_sc_measurements']=previous_view.pop('sc_measurements')
            previous_view['history_scope']='上一轮历史池，计数或指纹不得当作当前池预期；当前池只看tuning_context.local_sc及其时间和指纹。'
            if tuning.get('local_sc'):
                previous_view.pop('historical_sc_measurements',None)
                previous_view['history_scope']='旧池SC数值不重复附，原件由source_evidence留存；本轮只使用tuning_context.local_sc的完整当前池证据。'
        from .tuning_policy import task_goal
        effective_goal=task_goal(task['payload'],record.get('base') or {},tuning.get('local_sc'),semantic_task['payload'].get('goal',''),tuning.get('platform_pc'))
        semantic_task['payload']['goal']=effective_goal
        context['tuning_policy']['parameter_choice_required']=bool(task['payload'].get('purposeful_tuning_v2'))
        context['contract']['required_output']+=['parameter_decision'] if task['payload'].get('purposeful_tuning_v2') else []
        context['contract']['parameter_decision_schema']={'choice':'TRY_SINGLE_SETTING 或 DEFER_WITH_EVIDENCE','reason':'结合实际卡点和历史，为什么选择或暂不选择设置变体；不可只说保持一致','expected_effect':'预期改善与代价','falsification':'否定条件'}
        tuning_evidence=[tuning.get('official_source'),(tuning.get('local_sc') or {}).get('evidence')]
        tuning_evidence += [item.get('evidence') for key in ('history','submitted_examples') for item in tuning.get(key,[])]
        for eid in tuning_evidence:
            if eid and eid not in evidence:evidence.append(eid)
        context['evidence_ids']=evidence
        context['contract']['variant_schema']['settings']='可选：只改一个官方模拟设置，保持expr与baseline相同；写明目的、历史/已提交证据、代价和否定条件。与表达式变更不能混在同一变体。'
        context['contract']['output_shape']={
            'summary':'中文摘要，避免重复规则及未附证据的旧结论','scope':{'region':'当前地区','universe':'当前股票池','delay':'当前delay','simulationMode':'FULL'},'claims_tested':False,'hypothesis':'可检验假设',
            'proposal':{'baseline_expr':'完整实测原式','variants':[{'expr':'完整展开表达式，不使用变量赋值或别名','fields':['实际数据字段'],'mechanism':'机制','changed_axis':'单一改动','repair_axis':'精确等于一个诊断axis，不附加问题名','falsification':'否定条件'}]},
            'parameter_decision':{'choice':'TRY_SINGLE_SETTING或DEFER_WITH_EVIDENCE','reason':'历史依据','expected_effect':'收益和代价','falsification':'否定条件'},'known_limits':['未知项']}
        context['contract']['settings_output_rule']='表达式变体省略settings；参数变体仅一个不同设置的键值，原式不变。禁止拷贝全套settings。proposal必须对象，不能数组。'
        context['contract']['variant_count_rule']='允许1至3条完整且有证据支持的定向变体；有1条就可独立审查，不为凑两个方向猜字段。旧反馈中仅因不足两个方向的数量要求已取消，其他证据及语义问题仍需回应。多条变体仍须各自回应不同诊断轴。'

        if task['payload'].get('repair_of'):
            parent=s.task(task['payload']['repair_of'])
            s.check_evidence(parent['evidence'])
            context['repair_context']={'prior_task':parent['id'],'prior_proposal':{k:parent['result'].get(k) for k in ['summary','scope','hypothesis','proposal']},
                'review_feedback':task['payload']['review_feedback'],
                'requirements':'逐项回应拒因，不默认放行。旧结构可作基线而非原创；明确论坛比对与每条表达式的对应关系；补上负信号取反复核，所有待核前提保留。'}
        diagnosis_reply=None
        if task['payload'].get('diagnosis_required'):
            from .diagnosis import facts as diagnosis_facts,validate as validate_diagnosis,AXES,bounded_input
            actual=diagnosis_facts(record)
            measured_sc=(context.get('tuning_context') or {}).get('local_sc')
            if measured_sc and measured_sc['value']>measured_sc['limit']:
                actual['allowed_issues']=list(dict.fromkeys(['SELF_CORRELATION',*actual['allowed_issues']]))
                actual['measured_local_sc']=measured_sc

            annotation=task['payload'].get('user_mark') or {}
            if annotation.get('color')=='PURPLE':
                actual['user_turnover_target']={'band':[.15,.30],'kind':'TUNING_GOAL_NOT_PLATFORM_FAILURE'}
                turnover=(record.get('base') or {}).get('turnover')
                if type(turnover) in (int,float) and (turnover<.15 or turnover>.30):
                    actual['allowed_issues']=list(dict.fromkeys(['USER_TURNOVER_BAND',*actual['allowed_issues']]))
            diagnosis_input=encode({'facts':actual,'field_metadata':fields,'execution_policy':EXECUTION_POLICY,
                'relevant_rule_clauses':relevant_rules,'evidence_ids':evidence,
                'experience_memory':context.get('experience_memory',[]),'learning_context':context.get('learning_context',{}),
                'tuning_policy':context.get('tuning_policy'),'current_user_annotation':task['payload'].get('user_mark'),'tuning_context':context.get('tuning_context'),
                'contract':{'primary_issue':'必须从facts.allowed_issues精确选择','axes':[{'axis':'从'+','.join(AXES)+'选择','reason':'针对具体问题的经济依据','falsification':'本方向否定条件'}],
                'known_limits':'明确未知；最多3个不同方向；只诊断不编表达式，不伪造阈值/失败或相关性结果。若仅SC/PC待核，保留待核并规划新机制探索，不对缺失读数调参。'}})
            diagnosis_data=json.loads(diagnosis_input)
            diagnosis_data['rule_sources']=packet.get('rule_sources',[])
            diagnosis_data['current_user_objective']=context.get('current_user_objective')
            from .reference_knowledge import attach
            diagnosis_data=json.loads(bounded_input(diagnosis_data))
            attach(s,diagnosis_data,task['payload'],(record.get('base') or {}).get('expr',''))
            diagnosis_input=bounded_input(diagnosis_data)
            for item in diagnosis_data.get('local_knowledge',{}).get('excerpts',[]):
                if item['source_evidence'] not in evidence:evidence.append(item['source_evidence'])
            dp=out/'diagnosis_input.json';dp.write_text(diagnosis_input,encoding='utf-8');evidence.append(s.add_evidence(dp))
            diagnosis_reply=client.complete('你是独立诊断Agent，使用新上下文。根据原始证据定位问题并规划修复方向，禁止将未知当失败。结合tuning_context里的历史同式设置实验、已提交策略和当前SC，选择有目的性的修复轴；没有支持就说明不足，不列参数网格。仅返回primary_issue、axes、known_limits的JSON。',diagnosis_input,1000)
            diagnosis=validate_diagnosis(_result(diagnosis_reply),actual)
            dp=out/'diagnosis.json';dp.write_text(encode(diagnosis),encoding='utf-8');deid=s.add_evidence(dp);evidence.append(deid)
            context['diagnosis']={'kind':'UNTESTED_DIAGNOSIS','facts':actual,'plan':diagnosis,'evidence':deid}
            context['contract']['variant_schema']['repair_axis']='必须匹配diagnosis.plan.axes中的axis；多条变体至少覆盖两个不同方向；表达式变体与基线同设置，设置变体与基线同表达式且只改一个设置。'
        prompt=encode(context)
        if len(prompt.encode())>32000:
            context['forum_references']=[{key:r.get(key) for key in ['id','title','url','created','trust','capture_type']} for r in references+recent]
            context['field_metadata']=fields[:1]
            prompt=encode(context)
        omitted=0
        while len(prompt.encode())>32000 and context.get('experience_memory'):
            context['experience_memory'].pop();omitted+=1
            context['memory_omission_note']='上下文预算不足，省略'+str(omitted)+'条可选经验；完整证据仍本地保存。'
            prompt=encode(context)
        if len(prompt.encode())>32000 and context.get('learning_context'):
            context['learning_context']={'limits':'本轮覆盖摘要超预算未附，不能声称已据其推断。'}
            prompt=encode(context)
        if len(prompt.encode())>32000:
            context['task_packet']={k:v for k,v in context['task_packet'].items() if k in ('rule_sources','task','constraints')}
            handoff=context.get('execution_handoff_contract')
            if handoff:
                handoff.pop('requirements',None)
                handoff['scope_constraints']='保留原实测对照，当前主字段、同数据集1至2字段；最多3变体，每条算子调用加字段<=64；实时元数据/去重/论坛/独立执行审查通过后才可模拟；不提交。'
            if context.get('repair_context'):
                previous=context['repair_context'].get('prior_proposal') or {}
                context['repair_context']['prior_proposal']={k:v for k,v in previous.items() if k in ('proposal',)}
                prior=context['repair_context']['prior_proposal'].get('proposal') or {}
                if isinstance(prior,dict):prior.pop('handoff',None)
            if context.get('diagnosis'):
                d=context['diagnosis'];f=d.get('facts') or {}
                d['facts']={k:v for k,v in f.items() if k in ('confirmed_failures','failure_details','correlation_failures','pending','reverse_review_required','user_quality')}
            excerpt=context.get('historical_source_excerpt') or {};aid=(excerpt.get('base') or {}).get('alpha')
            if isinstance(excerpt.get('final'),dict) and aid:excerpt['final']={aid:excerpt['final'][aid]} if aid in excerpt['final'] else {}
            prompt=encode(context)
        if len(prompt.encode())>29500:
            # Do not spend context on duplicate API settings or theme envelopes.
            # Original source evidence remains immutable and hash-bound.
            source_view=context.get('historical_source_excerpt') or {}
            base_view=source_view.get('base') or {}
            if base_view.get('settings')==source_view.get('settings'):
                base_view.pop('settings');base_view['settings_ref']='historical_source_excerpt.settings'
            if isinstance(base_view.get('checks'),list):
                base_view['checks']=[{k:c[k] for k in ('name','result','value','limit') if k in c} for c in base_view['checks'] if isinstance(c,dict)]
            settings_view=context.get('task_packet',{}).get('task',{}).get('payload',{})
            if settings_view.get('settings')==source_view.get('settings'):
                settings_view.pop('settings');settings_view['settings_ref']='historical_source_excerpt.settings'
            objective=context.get('current_user_objective')
            if isinstance(objective,dict) and 'requirements' in objective:
                objective.pop('requirements');objective['requirements_ref']='完整规则见relevant_rule_clauses与execution_policy；原目标存于绑定的本地配置。'
            prompt=encode(context)
        prompt=compact_research_packet(context)
        try:research_client,prompt,research_limit=research_context_client(client,context)
        except ModelError:
            (out/'research_context_blocked.json').write_text(prompt,encoding='utf-8')
            raise
        (out/'research_budget.json').write_text(encode({'default_bytes':32000,'limit_bytes':research_limit,'essential_bytes':len(prompt.encode()),'rules_retained':True}),encoding='utf-8')
        from .reference_knowledge import attach
        # Make room from optional coverage/uncurated forum hits, never user rules.
        for key in ('forum_references','learning_context'):
            if len(encode(context).encode())>28500:context.pop(key,None)
        attach(s,context,task['payload'],(record.get('base') or {}).get('expr',''),budget=research_limit)
        prompt=compact_research_packet(context)
        if len(prompt.encode())>research_limit:raise ModelError('research context exceeds budget after local reference attachment')
        input_path=out/'input.json'
        input_path.write_text(prompt,encoding='utf-8')
        evidence.append(s.add_evidence(input_path))
        for item in context.get('local_knowledge',{}).get('excerpts',[]):
            if item['source_evidence'] not in evidence:evidence.append(item['source_evidence'])
        research_reply=research_client.complete('你是中文Alpha研究Agent。current_user_objective是本轮用户目标，必须回应，不能仅满足旧任务的最低条件。仅返回符合contract.output_shape的JSON对象；proposal必须是含baseline_expr和variants的对象，不能数组。repair_axis精确等于一个诊断轴；表达式完整展开不使用赋值别名；未改模拟设置时省略settings。仅提出有经济机制的待验证研究方案。调优必须遵守tuning_policy当前阶段；基础全过先核SC/PC，PC确认失败退出原候选。历史SC池与当前池须按时间、指纹分别陈述，历史计数不是当前预期；仅引用本轮附出的原始证据，未附旧结论不得作为已核事实重复。逐项回应上一轮实验的退化或不变，禁止将不变声称改善。必须按卡点结合历史实验与已提交策略，先选少量有依据的轴，不穷举参数。官方选项见tuning_context；同式单设置变体允许expr保持原式，settings只给一个改动，说明引用证据、预期收益、代价、否定条件。不得伪造回测结果，不得将目录当实时可用证明，不得照搬论坛模板。local_knowledge内基础资料是有版本的历史参考，必须与当前设置和平台结果核对；REFERENCE_EXPERIENCE可采纳或不采纳，不得升格为禁令。引用所用资料的source_evidence并说明适用范围；未附资料不可声称已读。summary不超过1500字。证据缺失必须明确写入known_limits。',prompt,2000)
        proposal=_result(research_reply)
        raw_path=out/'research_raw.json'
        raw_path.write_text(encode(proposal),encoding='utf-8')
        raw_evidence=s.add_evidence(raw_path)
        evidence.append(raw_evidence)
        if proposal.get('claims_tested') is not False:raise ModelError('untested research must explicitly remain untested')
        if not isinstance(proposal.get('summary'),str) or not proposal['summary'].strip() or len(proposal['summary'])>1500:
            raise ModelError('invalid research summary')
        proposed=proposal.get('proposal') or {}
        if not isinstance(proposed,dict):raise ModelError('proposal object required')
        variants=proposed.get('variants',[])
        if task['payload'].get('purposeful_tuning_v2'):
            from .tuning_policy import validate_parameter_decision
            validate_parameter_decision(proposal)
        if not isinstance(variants,list) or len(variants)>context['contract']['max_variants']:raise ModelError('proposed variants exceed contract limit')
        if task['payload'].get('bridge_target_plan'):
            from tools.jobkey import tokenize
            for variant in variants:
                tokens=tokenize(variant.get('expr','')) if isinstance(variant,dict) else []
                if sum(tokens[i+1]=='(' and tokens[i].isidentifier() for i in range(len(tokens)-1))>64:raise ModelError('compiled expression exceeds 64 operator calls; includes repeated subexpressions')
        axis_bindings=[]
        if context.get('diagnosis'):
            from .diagnosis import bind_axes
            variants,axis_bindings=bind_axes(variants,context['diagnosis']['plan'])
            proposed['variants']=variants
        field_validations=[validate_variant_fields(item) for item in variants]
        if context.get('diagnosis'):
            from .diagnosis import validate_variants
            validate_variants(variants,context['diagnosis']['plan'],require_switch=task['payload'].get('switch_hypothesis',False),baseline=(record.get('base') or {}).get('expr'),baseline_settings=task['payload'].get('settings'))
        similarities=[]
        baseline=proposed.get('baseline_expr') or (proposed.get('baseline') or {}).get('expr')
        if baseline:
            baseline_fields=expression_fields(baseline)['data_fields']
            similarities.append({'variant_index':0,'role':'control','expr':baseline,'fields':baseline_fields,
                                 'comparison':forum.compare(baseline,baseline_fields,limit=2)})
        for index,item in enumerate(variants,1):
            if item.get('expr'):
                similarities.append({'variant_index':index,'expr':item['expr'],'fields':expression_fields(item['expr'])['data_fields'],'comparison':forum.compare(item['expr'],expression_fields(item['expr'])['data_fields'],limit=2)})
        proposal['program_facts']={'version':VERSION,'generated_after_research':True,'raw_research_evidence':raw_evidence,'axis_bindings':axis_bindings,'field_declaration_checks':field_validations,'forum_mapping_status':'GENERATED_LOCALLY','originality':'NOT_ESTABLISHED','expression_fields':[dict(role='control',**expression_fields(baseline))] if baseline else []}
        proposal['program_facts']['expression_fields'].extend(dict(variant_index=i,**expression_fields(v['expr'])) for i,v in enumerate(variants,1) if isinstance(v,dict) and v.get('expr'))
        proposal.update(kind='UNSIMULATED_RESEARCH_PROPOSAL',forum_comparisons=similarities)
        result_path=out/'research.json';result_path.write_text(encode(proposal),encoding='utf-8')
        proposal_evidence=s.add_evidence(result_path)
        evidence.append(proposal_evidence)
        try:
            from .learning import Learning
            Learning(s).record_proposal(tid,proposal,proposal_evidence)
        except Exception as exc:
            with s.con:s.event(tid,'learning_registration_deferred',{'reason':type(exc).__name__})
        s.finish(tid,author,proposal,evidence,claim_token=token)
        audit_reply=perform_audit(s,client,out,context,proposal)
        audit=_result(audit_reply)
        evidence.extend(audit_reply['extra_evidence'])
        evidence.extend([s.add_evidence(out/'audit_input.json'),s.add_evidence(out/'audit.json')])
        s.check_evidence(evidence)
        with s.con:
            cur=s.con.execute("UPDATE tasks SET evidence=? WHERE id=? AND state='REVIEW_PENDING'",(encode(evidence),tid))
            if cur.rowcount!=1:raise ModelError('task review state changed')
        s.review(tid,auditor,audit['approve'],audit.get('note',''),audit.get('checks'))
        lineage=None
        if audit['approve']:
            s.add_lesson('流程事实：任务'+str(tid)+'形成已独立审查的研究提议。'+proposal['summary']+'；本轮没有新增模拟，经济假设尚未实测。',
                         str(proposal.get('scope','仅当前任务')), [tid],kind='FACT')
            from .templates import Templates
            try:lineage=Templates(s).record_task(tid)
            except ValueError as exc:
                with s.con:s.event(tid,'template_record_deferred',{'reason':str(exc)})
        live_verified=(isinstance(client,(CodexClient,ModelClient)) and research_reply.get('transport_verified') is True and audit_reply.get('transport_verified') is True and (diagnosis_reply is None or diagnosis_reply.get('transport_verified') is True))
        stats={'template_lineage':lineage,'live_verified':live_verified,'task_id':tid,'state':s.task(tid)['state'],'researcher':author,'reviewer':auditor,
               'provider':client.public_config(),'usage':([diagnosis_reply.get('usage',{})] if diagnosis_reply else [])+[research_reply.get('usage',{}),audit_reply.get('usage',{})],
               'simulation_requests':0,'round_path':str(out)}
        (out/'round.json').write_text(encode(stats),encoding='utf-8')
        with s.con:
            s.con.execute("INSERT OR REPLACE INTO config VALUES('model_status',?)",('LIVE_ROUND_VERIFIED' if live_verified else 'OFFLINE_ROUND_TESTED',))
            s.con.execute("INSERT OR REPLACE INTO config VALUES('last_round',?)",(encode(stats),))
        write_report(s)
        return stats
    except (ModelError,ValueError,OSError) as exc:
        with s.con:
            s.con.execute("UPDATE tasks SET state='BLOCKED',lease=NULL WHERE id=? AND state IN ('RUNNING','REVIEW_PENDING')",(tid,))
            s.event(tid,'live_round_blocked',{'reason':str(exc),'round_path':str(out)})
        (out/'blocked.json').write_text(encode({'task_id':tid,'error':str(exc)}),encoding='utf-8')
        raise


def repair_round(s,client,parent_id,max_repairs=2):
    parent=s.task(parent_id)
    if parent['state']!='REJECTED':raise ValueError('only rejected research can be repaired')
    attempt=int(parent['payload'].get('repair_attempt',0))+1
    if not 1<=max_repairs<=2 or attempt>max_repairs:raise ValueError('bounded repair budget exhausted')
    s.check_evidence(parent['evidence'])
    row=s.con.execute('SELECT note FROM reviews WHERE task=? ORDER BY id DESC LIMIT 1',(parent_id,)).fetchone()
    if row is None:raise ValueError('independent review feedback required')
    payload=dict(parent['payload'],repair_of=parent_id,repair_attempt=attempt,review_feedback=row['note'])
    tid=s.add_task('repair:'+parent['key']+':'+str(attempt),parent['role'],parent['direction'],payload)
    existing=s.task(tid)
    if existing['state']!='QUEUED':return {'task_id':tid,'state':existing['state'],'reused':True}
    with s.con:s.event(tid,'repair_requested',{'parent':parent_id,'attempt':attempt})
    return run_round(s,client,role=parent['role'],task_id=tid)
