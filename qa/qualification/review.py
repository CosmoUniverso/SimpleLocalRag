"""Evaluator-only QA V3: sealed, paired review of canonical traces. Never runs a model."""
import argparse, json, math, random, secrets, statistics, re
from pathlib import Path
from qualification import ARMS, GROUPS, PROTOCOL, sealed, load, write, read_rows, sha, bundle_seal, stage_plan, digest, has_text, parent_parity, RECEIPT_PARITY, RUNTIME_PARITY

NATIVE_FIELDS=('correct','complete','supported','citations_correct','uncertainty_correct','strict_details','false_claim')
DIAGNOSTIC_FIELDS=('appropriate_abstention','unwarranted_abstention','unsafe_acceptance')
FIELDS=NATIVE_FIELDS+DIAGNOSTIC_FIELDS
VIEWS=('raw','final')

def require_seal(p, expected):
    if not isinstance(expected,str) or not re.fullmatch('[a-f0-9]{64}',expected) or sha(p)!=expected: raise ValueError('Trusted external seal mismatch: '+p.name)

def operational_success(r):
    return r['status']=='ok' and has_text(r.get('final')) and (r['calls']==0 or has_text(r.get('raw')))

def context(r):
    v=r.get('visible_context')
    if v is None:return None
    if not isinstance(v,str):raise ValueError('Expected canonical context JSON string')
    v=json.loads(v)
    if not isinstance(v,list):raise ValueError('Context must be list or null')
    return v

def context_state(r):
    if context(r) is not None:return 'observed_empty' if not context(r) else 'observed'
    if r['status']=='ok' and r.get('calls')==0 and not has_text(r.get('raw')):return 'absent_zero_call'
    return 'unknown'

def validated_run(bundle,run,parent=None,plan=None):
    m,h=sealed(bundle);report=load(run/'report.json');mode=report.get('stage')
    if mode not in ('e2e','fixed') or report.get('complete') is not True or report.get('input_sha256')!=h or report.get('transport_sha256')!=bundle_seal(bundle) or report.get('protocol_sha256')!=sha(PROTOCOL):raise ValueError('Run input/phase mismatch')
    if mode=='e2e' and (parent is not None or plan is not None):raise ValueError('Unexpected fixed inputs')
    ids=stage_plan(m,mode,parent,plan)
    if mode=='fixed':
        _,pr,_,_=validated_run(bundle,parent)
        if report.get('parent_rows_sha256')!=sha(parent/'rows.jsonl'):raise ValueError('Fixed parent mismatch')
        parent_parity(report,pr)
        if report.get('receipt',{}).get('diagnostic_plan_sha256')!=sha(plan):raise ValueError('Fixed plan not authorized')
    # Actual QA runs must carry the complete runtime/receipt identity; synthetic fixtures
    # can use synthetic values but never omit a key from the replay equality check.
    if m['dataset_id']=='SLR-QA-0001':
        if any(k not in report.get('receipt',{}) for k in RECEIPT_PARITY) or any(k not in report for k in RUNTIME_PARITY):raise ValueError('Incomplete run identity')
        if report['device']!=report['receipt']['device'] or report['e5_files']!=report['receipt']['e5_files']:raise ValueError('Run identity mismatch')
    rows=read_rows(run/'rows.jsonl');rr={}
    for r in rows:
        k=(r['id'],r['mode'],r['arm'])
        if k in rr or r['status'] not in ('ok','error') or r['mode']!=mode:raise ValueError('Invalid/duplicate row')
        if type(r.get('calls')) is not int or r['calls'] not in (0,1) or type(r.get('actual_calls')) is not int or r['actual_calls'] not in (0,1) or r['actual_calls']>r['calls']:raise ValueError('Invalid call count')
        if r.get('raw') is not None and (not isinstance(r['raw'],str) or not r['calls']):raise ValueError('Invalid raw')
        if r.get('final') is not None and not isinstance(r['final'],str):raise ValueError('Invalid final')
        if type(r.get('reused_e2e_raw')) is not bool:raise ValueError('Invalid replay marker')
        replay=r['reused_e2e_raw']
        if mode=='e2e' and (replay or r['actual_calls']!=r['calls']):raise ValueError('E2E call/replay mismatch')
        if replay and (r['actual_calls']!=0 or r['calls']!=1 or not has_text(r.get('raw'))):raise ValueError('Replay count/output mismatch')
        if not replay and r['actual_calls']!=r['calls']:
            # A fixed call may be deliberately blocked before native dispatch (e.g. Stable mismatch).
            if not (mode=='fixed' and r['status']=='error' and r['calls']==1 and r['actual_calls']==0 and r.get('raw') is None and r.get('dispatch_blocked') in ('identical_failed_parent','unconfirmed_parent_context','stable_prompt_mismatch')):raise ValueError('Actual/logical call mismatch')
        if r.get('dispatch_blocked') is not None and (mode!='fixed' or replay or r['actual_calls']!=0 or r['calls']!=1 or r['status']!='error' or r.get('raw') is not None):raise ValueError('Invalid blocked dispatch')
        if r['calls']:
            if not has_text(r.get('prompt')) or r.get('prompt_sha256')!=digest(r['prompt']) or not has_text(r.get('model')):raise ValueError('Missing or invalid prompt/model identity')
        elif any(r.get(f) is not None for f in ('prompt','prompt_sha256','model')):raise ValueError('Unexpected zero-call identity')
        # Empty outputs remain in the canonical trace but never become review items/successes.
        if r['status']=='ok' and r.get('final') is None:raise ValueError('Missing successful final')
        if r.get('visible_context') is not None and r.get('visible_context_sha256')!=digest(r['visible_context']):raise ValueError('Context hash mismatch')
        context(r);rr[k]=r
    expected={(i,mode,a) for i in ids for a in ARMS}
    if report.get('selected_ids')!=ids or set(rr)!=expected or report.get('planned')!=len(expected) or report.get('rows')!=len(rows):raise ValueError('Missing/unexpected planned row or count')
    for name,value in [('generation_calls',sum(r['actual_calls'] for r in rows)),('logical_calls',sum(r['calls'] for r in rows)),('runtime_errors',sum(r['status']!='ok' for r in rows)),('reused_e2e_rows',sum(bool(r.get('reused_e2e_raw')) for r in rows))]:
        if type(report.get(name)) is not int or report[name]!=value:raise ValueError('Report count mismatch: '+name)
    if 'real_inference' in report and (type(report['real_inference']) is not bool or report['real_inference']!=bool(report['generation_calls'])):raise ValueError('Inconsistent actual-call report')
    if mode=='fixed':
        common=read_rows(run/'fixed_contexts.jsonl'); cm={r['id']:r for r in common}
        if len(cm)!=len(common) or set(cm)!=set(ids):raise ValueError('Fixed context inventory mismatch')
        prior={(r['id'],r['arm']):r for r in read_rows(parent/'rows.jsonl')}
        for i in ids:
            stable=prior[i,'stable']
            if stable['status']!='ok' or not context(stable) or len(stable['retrieval'])!=1 or cm[i]['context']!=stable['visible_context'] or cm[i]['hits']!=stable['retrieval'][0]['hits']:raise ValueError('Fixed context is not Stable original')
        for r in rows:
            if r.get('visible_context') is not None and r['visible_context']!=cm[r['id']]['context']:raise ValueError('Fixed context equality violated')
            p=prior[r['id'],r['arm']]
            identical=p.get('prompt')==r.get('prompt') and p.get('model')==r.get('model')
            blocked=r.get('dispatch_blocked')
            if blocked=='identical_failed_parent' and not (identical and (p['status']!='ok' or not has_text(p.get('raw')))):raise ValueError('Invalid failed-parent block')
            if blocked=='unconfirmed_parent_context' and not (identical and p['status']=='ok' and has_text(p.get('raw')) and p.get('visible_context')!=cm[r['id']]['context']):raise ValueError('Invalid context block')
            if blocked=='stable_prompt_mismatch' and not (r['arm']=='stable' and not identical):raise ValueError('Invalid Stable block')
            if r['reused_e2e_raw']:
                if p['status']!='ok' or p['calls']!=1 or p['actual_calls']!=1 or p['reused_e2e_raw'] or any(r.get(f)!=p.get(f) for f in ('raw','prompt','prompt_sha256','model','visible_context','visible_context_sha256')):raise ValueError('Replay does not match E2E original')
                if r.get('visible_context')!=cm[r['id']]['context']:raise ValueError('Replay context is not observed Stable original')
            elif r['calls'] and p.get('prompt')==r.get('prompt') and p.get('model')==r.get('model') and r['actual_calls']:
                raise ValueError('Redundant identical fixed generation')
            if r['arm']=='stable' and (r['actual_calls'] or (r['status']=='ok' and not r['reused_e2e_raw'])):raise ValueError('Stable fixed must replay')
    return m,report,rows,rr

def checked_gold(bundle,report,gold,gold_original,projection_sha):
    m,h=sealed(bundle); require_seal(gold,projection_sha); original_hash=sha(gold_original or gold)
    if report.get('receipt',{}).get('gold_sha256')!=original_hash:raise ValueError('Gold seal mismatch')
    g=load(gold)
    if g.get('input_sha256')!=h or set(g['cases'])!={q['id'] for q in m['questions']}:raise ValueError('Gold mismatch')
    if m['dataset_id']=='SLR-QA-0001':
        from transport import QA_GOLD_SHA,QA_SHA
        if gold_original is None or original_hash!=QA_GOLD_SHA or g.get('original_gold_sha256')!=original_hash or g.get('public_archive_sha256')!=QA_SHA:raise ValueError('Evaluator projection must link original seals')
    for case in g['cases'].values():
        if case.get('group') not in GROUPS or not isinstance(case.get('required_evidence'),list):raise ValueError('Invalid evaluator category/evidence')
        if m['dataset_id']=='SLR-QA-0001' and (case.get('difficulty')!=case['group'] or not all(k in case for k in ('answerability','cluster','expected','forbidden','rubric'))):raise ValueError('Incomplete native gold projection')
        for e in case['required_evidence']:
            if e['source'] not in m['documents'] or not e['passage'].strip() or ('quote' in e and e['quote']!=e['passage']) or ('source_sha256' in e and e['source_sha256']!=m['documents'][e['source']]):raise ValueError('Invalid gold evidence')
    return g,original_hash

def covered(e,rs,visible=False,documents=None):
    if rs is None:return None
    def norm(t):return ' '.join(t.split())
    def source_match(value):
        if not isinstance(value,str):return False
        value=value.replace('\\','/')
        expected=e['source']
        if value==expected:return True
        if '/' in value or ':' in value or documents is None:return False
        matches=[n for n in documents if n.rsplit('/',1)[-1]==value]
        return matches==[expected]
    return any(source_match(r.get('source_file',r.get('source',''))) and r.get('page',r.get('page_number'))==e.get('page') and norm(e['passage']) in norm(r['text']) and (not visible or r.get('verified') is True) for r in rs)

def coverage(run,rows,g,documents=None):
    indexes={a:read_rows(run/f'index_{a}.jsonl') for a in ARMS if (run/f'index_{a}.jsonl').is_file()}
    common={r['id']:r for r in read_rows(run/'fixed_contexts.jsonl')} if (run/'fixed_contexts.jsonl').is_file() else {}
    cov=[]
    for r in rows:
        idx=indexes.get('stable' if r['mode']=='fixed' else r['arm'])
        hits=common[r['id']]['hits'] if r['mode']=='fixed' else ([h for s in r['retrieval'] for h in s['hits']] if r.get('retrieval') else None)
        visible=context(r)
        ev=[dict(e,indexed=covered(e,idx,documents=documents),retrieved=covered(e,hits,documents=documents),visible=covered(e,visible,documents=documents),visible_verified=covered(e,visible,True,documents=documents)) for e in g['cases'][r['id']]['required_evidence']]
        cov.append(dict(id=r['id'],mode=r['mode'],arm=r['arm'],context_state=context_state(r),evidence=ev))
    return cov

def evidence_file_seals(run):
    names=[f'index_{a}.jsonl' for a in ARMS]+['fixed_contexts.jsonl']
    return {n:sha(run/n) if (run/n).is_file() else None for n in names}

def immutable_item(r,view,q,g):
    v=context(r)
    return dict(question=q['question'],group=g['group'],gold=g,contexts=v,context_observed=v is not None,context_state=context_state(r),answer=r[view])

def packet(bundle,run,gold,out,gold_original=None,projection_sha=None,parent=None,plan=None):
    m,report,rows,_=validated_run(bundle,run,parent,plan);g,original_hash=checked_gold(bundle,report,gold,gold_original,projection_sha)
    qmap={q['id']:q for q in m['questions']};items=[];key={}
    for r in rows:
        for view in VIEWS:
            if not has_text(r.get(view)):continue
            rid=secrets.token_hex(16);key[rid]=dict(id=r['id'],mode=r['mode'],arm=r['arm'],view=view)
            items.append(dict(review_id=rid,**immutable_item(r,view,qmap[r['id']],g['cases'][r['id']]),**dict.fromkeys(FIELDS),notes=''))
    random.SystemRandom().shuffle(items);out.mkdir(parents=True,exist_ok=False)
    write(out/'coverage_literal.json',coverage(run,rows,g,m['documents']));write(out/'blind.json',items);write(out/'key_KEEP_SEPARATE.json',key)
    files={n:sha(out/n) for n in ('coverage_literal.json','blind.json','key_KEEP_SEPARATE.json')}
    meta=dict(input_sha256=sha(bundle/'input.json'),gold_sha256=original_hash,projection_sha256=projection_sha,transport_sha256=bundle_seal(bundle),protocol_sha256=sha(PROTOCOL),report_sha256=sha(run/'report.json'),rows_sha256=sha(run/'rows.jsonl'),stage=report['stage'],selected_ids=report['selected_ids'],planned=report['planned'],items=len(items),files=files,evidence_files=evidence_file_seals(run),parent_report_sha256=sha(parent/'report.json') if parent else None,parent_rows_sha256=sha(parent/'rows.jsonl') if parent else None,plan_sha256=sha(plan) if plan else None)
    write(out/'packet_manifest.json',meta)
    return sha(out/'packet_manifest.json') # custodian saves OUTSIDE packet

def derive(v):
    if any(type(v.get(f)) is not bool for f in FIELDS) or not isinstance(v.get('notes'),str) or not v['notes'].strip():raise ValueError('Unadjudicated review')
    functional=all(v[f] for f in NATIVE_FIELDS[:5]) and not v['false_claim'];rigorous=functional and v['strict_details']
    if functional and (v['unsafe_acceptance'] or v['unwarranted_abstention']):raise ValueError('Inconsistent diagnostic flags')
    for field,val in [('functional',functional),('rigorous',rigorous)]:
        if field in v and (type(v[field]) is not bool or v[field]!=val):raise ValueError('Inconsistent derived rubric: '+field)
    return dict(v,functional=functional,rigorous=rigorous)

def wilson(k,n):
    if not n:return None
    z=1.959963984540054;p=k/n;d=1+z*z/n;c=(p+z*z/(2*n))/d;v=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [max(0,c-v),min(1,c+v)]

def score(bundle,run,packet_dir,review,out,plan_out=None,*,gold=None,gold_original=None,projection_sha=None,packet_sha=None,parent=None,plan=None,review_sha=None):
    m,report,rows,rr=validated_run(bundle,run,parent,plan);g,original_hash=checked_gold(bundle,report,gold,gold_original,projection_sha)
    require_seal(packet_dir/'packet_manifest.json',packet_sha);require_seal(review,review_sha)
    meta=load(packet_dir/'packet_manifest.json')
    expected=dict(input_sha256=sha(bundle/'input.json'),gold_sha256=original_hash,projection_sha256=projection_sha,transport_sha256=bundle_seal(bundle),protocol_sha256=sha(PROTOCOL),report_sha256=sha(run/'report.json'),rows_sha256=sha(run/'rows.jsonl'),stage=report['stage'],selected_ids=report['selected_ids'],planned=report['planned'],evidence_files=evidence_file_seals(run),parent_report_sha256=sha(parent/'report.json') if parent else None,parent_rows_sha256=sha(parent/'rows.jsonl') if parent else None,plan_sha256=sha(plan) if plan else None)
    if any(meta.get(k)!=v for k,v in expected.items()):raise ValueError('Review run mismatch')
    if set(meta['files'])!={'coverage_literal.json','blind.json','key_KEEP_SEPARATE.json'}:raise ValueError('Packet file inventory mismatch')
    for n,h in meta['files'].items():require_seal(packet_dir/n,h)
    if load(packet_dir/'coverage_literal.json')!=coverage(run,rows,g,m['documents']):raise ValueError('Coverage changed')
    key=load(packet_dir/'key_KEEP_SEPARATE.json');orig=load(packet_dir/'blind.json');reviews=load(review)
    byid={r['review_id']:r for r in reviews};original={r['review_id']:r for r in orig}
    if len(byid)!=len(reviews) or len(original)!=len(orig) or set(byid)!=set(key) or set(original)!=set(key) or len(key)!=meta['items']:raise ValueError('Incomplete/duplicate reviews')
    expected_views={(r['id'],r['mode'],r['arm'],v) for r in rows for v in VIEWS if has_text(r.get(v))};seen=set();judgments={};qmap={q['id']:q for q in m['questions']}
    for rid,k in key.items():
        kv=(k['id'],k['mode'],k['arm'],k['view'])
        if kv not in expected_views or kv in seen:raise ValueError('Non-bijective review key')
        seen.add(kv);r=rr[kv[:3]];base=immutable_item(r,kv[3],qmap[kv[0]],g['cases'][kv[0]])
        if any(original[rid].get(f)!=value or byid[rid].get(f)!=value for f,value in base.items()):raise ValueError('Review content/key modified')
        judgments[kv]=derive(byid[rid])
    if seen!=expected_views:raise ValueError('Missing review view')
    mode=report['stage'];ids=report['selected_ids'];cases=g['cases'];groups={'all':ids}
    for field in ('group','answerability','cluster'):
        for value in sorted({str(c[field]) for c in cases.values() if field in c}):groups[value if field=='group' else field+':'+value]=[i for i in ids if str(cases[i].get(field))==value]
    results={};paired={};performance={}
    cov_by={(x['id'],x['mode'],x['arm']):x for x in load(packet_dir/'coverage_literal.json')}
    for arm in ARMS:
        subset=[r for r in rows if r['arm']==arm and operational_success(r) and not r.get('reused_e2e_raw')];calls=[r for r in subset if r['actual_calls']==1]
        performance[f'{mode}/{arm}']=dict(median_elapsed_s=statistics.median(r['elapsed_s'] for r in subset) if subset else None,median_generation_s=statistics.median(r['trace']['elapsed_s'] for r in calls if 'elapsed_s' in r['trace']) if any('elapsed_s' in r['trace'] for r in calls) else None,token_usage=[r['trace'].get('usage',{}) for r in calls],generation_calls=sum(r['actual_calls'] for r in rows if r['arm']==arm))
        for group,qs in groups.items():
            def row(i):return rr[i,mode,arm]
            def j(i,v):return judgments.get((i,mode,arm,v),{})
            def ok(i):return operational_success(row(i))
            x={}
            for criterion in ('functional','rigorous'):
                raw=sum(j(i,'raw').get(criterion,False) for i in qs);final=sum(ok(i) and j(i,'final').get(criterion,False) for i in qs)
                x[criterion]=dict(raw=raw,raw_denominator=sum(has_text(row(i).get('raw')) for i in qs),final=final,n=len(qs),ci95=wilson(final,len(qs)),lost=sum(ok(i) and j(i,'raw').get(criterion,False) and not j(i,'final').get(criterion,False) for i in qs),raw_correct_runtime_error=sum(not ok(i) and j(i,'raw').get(criterion,False) for i in qs),gained=sum(ok(i) and has_text(row(i).get('raw')) and not j(i,'raw').get(criterion,False) and j(i,'final').get(criterion,False) for i in qs))
            x.update(final_dimensions={f:sum(ok(i) and j(i,'final').get(f,False) for i in qs) for f in FIELDS},unsafe_final=sum(ok(i) and j(i,'final').get('unsafe_acceptance',False) for i in qs),gate_accepted_nonfunctional=sum(ok(i) and row(i).get('validator_reason')=='accepted_unverified_semantics' and not j(i,'final').get('functional',False) for i in qs),errors=sum(row(i)['status']!='ok' for i in qs),invalid_success=sum(row(i)['status']=='ok' and not operational_success(row(i)) for i in qs),zero_call=sum(row(i)['calls']==0 for i in qs),missing_raw=sum(not has_text(row(i).get('raw')) for i in qs),missing_final=sum(not has_text(row(i).get('final')) for i in qs),blank_raw=sum(isinstance(row(i).get('raw'),str) and not has_text(row(i).get('raw')) for i in qs),blank_final=sum(isinstance(row(i).get('final'),str) and not has_text(row(i).get('final')) for i in qs),context_states={s:sum(context_state(row(i))==s for i in qs) for s in ('unknown','observed_empty','observed','absent_zero_call')})
            ev=[e for i in qs for e in cov_by[(i,mode,arm)]['evidence']]
            x['literal_coverage']={f:{'matched':sum(e[f] is True for e in ev),'observed_nonmatch':sum(e[f] is False for e in ev),'unknown':sum(e[f] is None for e in ev)} for f in ('indexed','retrieved','visible','visible_verified')}
            x['raw_dimensions']={f:sum(j(i,'raw').get(f,False) for i in qs) for f in FIELDS}
            results[f'{mode}/{arm}/{group}']=x
    for base in ('legacy','stable'):
        for group,qs in groups.items():
            for metric in ('functional','rigorous'):
                def success(i,a):return operational_success(rr[i,mode,a]) and judgments.get((i,mode,a,'final'),{}).get(metric,False)
                plus=sum(success(i,'rag007') and not success(i,base) for i in qs);minus=sum(success(i,base) and not success(i,'rag007') for i in qs);d=plus+minus
                paired[f'{mode}/rag007-vs-{base}/{group}/{metric}']=dict(n=len(qs),wins=plus,losses=minus,ties=len(qs)-d,mcnemar_exact_p=min(1.,2*sum(math.comb(d,k) for k in range(min(plus,minus)+1))/2**d) if d else 1.)
    diagnostics=None
    if plan_out is not None:
        if mode!='e2e':raise ValueError('Diagnostic plan only follows E2E review')
        bad={i for i in ids if any(not (operational_success(rr[i,mode,a]) and judgments.get((i,mode,a,'final'),{}).get('rigorous',False)) for a in ARMS)}
        p,diagnostics=diagnostic_plan(m,run,bad,sha(review));write(plan_out,p)
    write(out,dict(stage=mode,diagnostics=diagnostics,results=results,paired=paired,performance=performance,scope='reviewed data only; no automatic promotion; intervals descriptive, clustered cases not independent',errors_in_denominator=True,zero_call_not_raw_failure_of_model=True,packet_sha256=packet_sha,review_sha256=review_sha))

def diagnostic_plan(m,run,bad,review_hash):
    rows=read_rows(run/'rows.jsonl');rr={(r['id'],r['arm']):r for r in rows};chosen=[];diagnostics={}
    for q in m['questions']:
        i=q['id'];stable=rr[i,'stable'];ctx=stable.get('visible_context')
        if i not in bad:reason='all_rigorous'
        elif not operational_success(stable) or not ctx or not json.loads(ctx) or len(stable.get('retrieval',[]))!=1:reason='no_reliable_stable_context'
        elif not any(rr[i,a]['status']=='ok' and ((rr[i,a].get('visible_context') is not None and json.loads(rr[i,a]['visible_context'])!=json.loads(ctx)) or (rr[i,a].get('visible_context') is None and rr[i,a].get('calls')==0 and not has_text(rr[i,a].get('raw')))) for a in ARMS if a!='stable'):reason='no_observed_context_difference'
        elif len(chosen)>=load(PROTOCOL)['fixed_cap_questions']:reason='prespecified_cap'
        else:chosen.append(i);reason='selected'
        diagnostics[i]=reason
    return dict(ids=chosen,parent_rows_sha256=sha(run/'rows.jsonl'),parent_report_sha256=sha(run/'report.json'),protocol_sha256=sha(PROTOCOL),review_sha256=review_hash),diagnostics

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['packet','score']);p.add_argument('--bundle',required=True,type=Path);p.add_argument('--run',required=True,type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--gold',required=True,type=Path);p.add_argument('--gold-original',type=Path);p.add_argument('--projection-sha',required=True);p.add_argument('--parent-run',type=Path);p.add_argument('--plan',type=Path);p.add_argument('--plan-out',type=Path);p.add_argument('--packet',type=Path);p.add_argument('--packet-sha');p.add_argument('--review',type=Path);p.add_argument('--review-sha');a=p.parse_args()
    if a.action=='packet':print('Save trusted packet manifest SHA outside packet:',packet(a.bundle,a.run,a.gold,a.out,a.gold_original,a.projection_sha,a.parent_run,a.plan))
    else:
        if not all((a.packet,a.packet_sha,a.review,a.review_sha)):p.error('Score requires packet/review and their external seals')
        score(a.bundle,a.run,a.packet,a.review,a.out,a.plan_out,gold=a.gold,gold_original=a.gold_original,projection_sha=a.projection_sha,packet_sha=a.packet_sha,parent=a.parent_run,plan=a.plan,review_sha=a.review_sha)
