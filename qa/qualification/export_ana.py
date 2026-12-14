"""Public trace projection for evaluator, no gold or inferred categories. Source rows retained separately."""
import argparse, json
from pathlib import Path
from qualification import read_rows,load,sha,append,write
from review import context_state

def export(run,out,native_view=False):
    out.mkdir(parents=True,exist_ok=False)
    report=load(run/'report.json'); rows=read_rows(run/'rows.jsonl'); fixed={r['id']:r for r in read_rows(run/'fixed_contexts.jsonl')} if (run/'fixed_contexts.jsonl').is_file() else {}
    for r in rows:
        visible=json.loads(r['visible_context']) if r.get('visible_context') is not None else None
        reason=r.get('validator_reason')
        # Only record explicitly observed decisions. Absence of gate is not acceptance.
        accepted=(reason=='accepted_unverified_semantics') if reason is not None else None
        append(out/'observations.jsonl',dict(id=r['id'],arm=r['arm'],mode=r['mode'],raw=r.get('raw'),final=r.get('final'),status=r['status'],error=r.get('error'),error_type=r.get('error_type'),visible_context=visible,context_observed=visible is not None,context_state=context_state(r),visible_context_sha256=r.get('visible_context_sha256'),hits=[h for search in r['retrieval'] for h in search['hits']] if r.get('retrieval') else fixed.get(r['id'],{}).get('hits'),timings={'elapsed_s':r['elapsed_s'],'retrieval_s':[s['seconds'] for s in r['retrieval']], 'generation_s':r.get('trace',{}).get('elapsed_s')},gate_accepted=accepted,gate_reason=reason,calls=r.get('calls'),actual_calls=r['actual_calls'],dispatch_blocked=r.get('dispatch_blocked'),prompt_sha256=r.get('prompt_sha256'),reused_e2e_raw=r['reused_e2e_raw']))
    # Optional lossy transport ONLY for the legacy native scorer's list-only parser.
    # Its coverage must not be used for unknown contexts. V3 reads canonical rows.
    if native_view:
        for row in read_rows(out/'observations.jsonl'):
            if row['visible_context'] is None:row['visible_context']=[]
            append(out/'native_list_view.jsonl',row)
    write(out/'receipt.json',dict(native_list_view_sha256=sha(out/'native_list_view.jsonl') if native_view else None,source_rows_sha256=sha(run/'rows.jsonl'),source_report_sha256=sha(run/'report.json'),observations_sha256=sha(out/'observations.jsonl'),stage=report['stage'],count=len(rows),scope='public observations; null if not observed'))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--native-view',action='store_true');a=p.parse_args();export(a.run,a.out,a.native_view)
