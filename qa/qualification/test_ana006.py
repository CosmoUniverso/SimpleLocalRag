"""Synthetic only. Reproduce the four ANA-006 infrastructure findings."""
import itertools,json,tempfile,unittest
from pathlib import Path
from qualification import ARMS,PROTOCOL,write,append,sha,digest,sealed,read_rows,stage_plan
from review import packet,score,derive,covered,diagnostic_plan,NATIVE_FIELDS,DIAGNOSTIC_FIELDS,validated_run
from export_ana import export

class Ana006(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.p=Path(td.name);self.bundle=self.p/'bundle';self.bundle.mkdir();(self.bundle/'documents').mkdir();doc=self.bundle/'documents'/'a.txt';doc.write_text('fictional evidence')
        self.questions=[dict(id=f'q{i}',question=f'Fictional question {i}?') for i in range(64)]
        self.m=dict(dataset_id='synthetic-only',split='qualification',provenance='fixture',documents={'a.txt':sha(doc)},questions=self.questions);write(self.bundle/'input.json',self.m);self.h=sealed(self.bundle)[1]
        self.gold=self.p/'projection.json';self.original=self.p/'opaque_original.zip';self.original.write_bytes(b'fictional external gold seal fixture')
        self.g=dict(input_sha256=self.h,cases={q['id']:dict(group=('direct','medium','vague','negative')[i%4],answerability=('answerable','partial','conflict','unanswerable')[i%4],cluster=f'dossier{i//8}',required_evidence=[dict(source='a.txt',page=2,passage='fictional evidence',source_sha256=sha(doc))],rubric='synthetic',expected=['fictional'],forbidden=[]) for i,q in enumerate(self.questions)});write(self.gold,self.g);self.gs=sha(self.gold)
        self.run=self.p/'run';self.run.mkdir();self.rows=[]
        for q in self.questions:
            for a in ARMS:
                c=json.dumps([dict(source='a.txt',page=2 if a=='stable' else 1,text='fictional evidence',verified=True)])
                self.rows.append(dict(id=q['id'],mode='e2e',arm=a,status='ok',calls=1,actual_calls=1,raw='raw fictional',final='final fictional',prompt='P '+a+' '+c,model='fixture-model',prompt_sha256=digest('P '+a+' '+c),visible_context=c,visible_context_sha256=digest(c),retrieval=[dict(hits=[dict(source_file='a.txt',page_number=2,text='fictional evidence')],seconds=.001)],trace={},elapsed_s=.1,reused_e2e_raw=False,validator_reason='accepted_unverified_semantics'))
        for a in ARMS:append(self.run/f'index_{a}.jsonl',dict(source_file='a.txt',page_number=2,text='fictional evidence'))
        self.save()
    def save(self,run=None,rows=None,stage='e2e',ids=None,parent=None,plan=None):
        run=run or self.run;rows=self.rows if rows is None else rows;ids=[q['id'] for q in self.questions] if ids is None else ids
        (run/'rows.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows));write(run/'report.json',dict(stage=stage,selected_ids=ids,complete=True,input_sha256=self.h,transport_sha256=None,protocol_sha256=sha(PROTOCOL),planned=len(ids)*3,rows=len(rows),generation_calls=sum(r['actual_calls'] for r in rows),logical_calls=sum(r['calls'] for r in rows),runtime_errors=sum(r['status']!='ok' for r in rows),reused_e2e_rows=sum(r['reused_e2e_raw'] for r in rows),parent_rows_sha256=sha(parent/'rows.jsonl') if parent else None,receipt=dict(gold_sha256=sha(self.original),diagnostic_plan_sha256=sha(plan) if plan else None)))
    def mkpacket(self,run=None,name='packet',parent=None,plan=None):
        p=self.p/name;seal=packet(self.bundle,run or self.run,self.gold,p,self.original,self.gs,parent,plan);return p,seal
    def fill(self,p):
        items=json.loads((p/'blind.json').read_text());
        for v in items:v.update(**dict.fromkeys(NATIVE_FIELDS,True),**dict.fromkeys(DIAGNOSTIC_FIELDS,False),notes='fixture adjudication');v['false_claim']=False
        f=p.parent/(p.name+'_review.json');write(f,items);return f,items
    def sc(self,p,seal,f,run=None,parent=None,plan=None):
        out=self.p/'scores.json';score(self.bundle,run or self.run,p,f,out,gold=self.gold,gold_original=self.original,projection_sha=self.gs,packet_sha=seal,review_sha=sha(f),parent=parent,plan=plan);return json.loads(out.read_text())
    def test_native_formula_all_128_combinations(self):
        # Independent implementation of the exact native rule documented in ANA-0006.
        for bits in itertools.product((False,True),repeat=7):
            c,co,s,ci,u,sd,fc=bits;v=dict(zip(NATIVE_FIELDS,bits));v.update(**dict.fromkeys(DIAGNOSTIC_FIELDS,False),notes='synthetic');d=derive(v);expected=c and co and s and ci and u and not fc
            self.assertEqual((d['functional'],d['rigorous']),(expected,expected and sd))
    def test_contradictory_claimed_success_rejected(self):
        v=dict.fromkeys(NATIVE_FIELDS,False);v.update(**dict.fromkeys(DIAGNOSTIC_FIELDS,False),notes='fixture',functional=True,rigorous=True)
        with self.assertRaisesRegex(ValueError,'derived rubric'):derive(v)
        del v['functional'];del v['rigorous'];del v['uncertainty_correct']
        with self.assertRaisesRegex(ValueError,'Unadjudicated'):derive(v)
    def test_null_empty_zero_call_error_raw_denominators(self):
        a,b,c=self.rows[0],self.rows[3],self.rows[6] # all Legacy
        a.update(visible_context=None,visible_context_sha256=None,status='error',final=None)
        b.update(visible_context='[]',visible_context_sha256=digest('[]'))
        c.update(visible_context=None,visible_context_sha256=None,raw=None,calls=0,actual_calls=0,prompt=None,prompt_sha256=None,model=None)
        self.save();p,seal=self.mkpacket();f,_=self.fill(p);o=self.sc(p,seal,f);x=o['results']['e2e/legacy/all'];self.assertEqual(x['functional']['raw_denominator'],63);self.assertEqual(x['functional']['raw'],63);self.assertEqual(x['functional']['final'],63);self.assertEqual(x['functional']['n'],64);self.assertEqual(x['functional']['raw_correct_runtime_error'],1);self.assertEqual(x['errors'],1);self.assertEqual(x['context_states']['unknown'],1);self.assertEqual(x['context_states']['observed_empty'],1);self.assertEqual(x['context_states']['absent_zero_call'],1);self.assertEqual(len(json.loads((p/'blind.json').read_text())),382)
        out=self.p/'export';export(self.run,out,True);obs=read_rows(out/'observations.jsonl');native=read_rows(out/'native_list_view.jsonl');self.assertIsNone(obs[0]['visible_context']);self.assertEqual(native[0]['visible_context'],[]);self.assertFalse(native[0]['context_observed']);self.assertTrue(native[3]['context_observed'])
    def test_page_and_unknown_coverage(self):
        e=self.g['cases']['q0']['required_evidence'][0];self.assertFalse(covered(e,[dict(source='a.txt',page=1,text=e['passage'],verified=True)],True));self.assertTrue(covered(e,[dict(source_file='a.txt',page_number=2,text=e['passage'])]));self.assertIsNone(covered(e,None));self.assertFalse(covered(e,[]))
        p,_=self.mkpacket();cov=json.loads((p/'coverage_literal.json').read_text());self.assertFalse(cov[0]['evidence'][0]['visible']);self.assertTrue(cov[1]['evidence'][0]['visible'])
    def test_partial_e2e_even_self_consistent_rejected(self):
        self.save(rows=self.rows[:3],ids=['q0']);
        with self.assertRaisesRegex(ValueError,'planned row'):self.mkpacket()
    def test_duplicate_rows_and_bad_report_counts_rejected(self):
        self.save(rows=self.rows[:-1]+[self.rows[0]]);
        with self.assertRaisesRegex(ValueError,'duplicate'):self.mkpacket()
        self.save();r=json.loads((self.run/'report.json').read_text());r['generation_calls']=0;write(self.run/'report.json',r)
        with self.assertRaisesRegex(ValueError,'count mismatch'):self.mkpacket()
    def test_key_swap_external_manifest_rejects(self):
        p,seal=self.mkpacket();f,_=self.fill(p);key=json.loads((p/'key_KEEP_SEPARATE.json').read_text());ids=list(key);key[ids[0]],key[ids[1]]=key[ids[1]],key[ids[0]];write(p/'key_KEEP_SEPARATE.json',key)
        with self.assertRaisesRegex(ValueError,'seal mismatch'):self.sc(p,seal,f)
        # Even if the internal manifest is rewritten, the trusted external seal fails.
        meta=json.loads((p/'packet_manifest.json').read_text());meta['files']['key_KEEP_SEPARATE.json']=sha(p/'key_KEEP_SEPARATE.json');write(p/'packet_manifest.json',meta)
        with self.assertRaisesRegex(ValueError,'seal mismatch'):self.sc(p,seal,f)
        # If a custodian mistakenly reseals a swapped key, the original-answer cross-check still rejects it.
        with self.assertRaisesRegex(ValueError,'content/key'):self.sc(p,sha(p/'packet_manifest.json'),f)
    def test_gold_projection_original_mutation(self):
        p,seal=self.mkpacket();f,_=self.fill(p);self.g['cases']['q0']['rubric']='changed';write(self.gold,self.g)
        with self.assertRaisesRegex(ValueError,'seal mismatch'):self.sc(p,seal,f)
        self.g['cases']['q0']['rubric']='synthetic';write(self.gold,self.g);self.original.write_bytes(b'modified original')
        with self.assertRaisesRegex(ValueError,'Gold seal mismatch'):self.sc(p,seal,f)
    def test_review_reorder_allowed_duplicate_and_content_edit_not(self):
        p,seal=self.mkpacket();f,items=self.fill(p);write(f,list(reversed(items)));self.assertEqual(self.sc(p,seal,f)['paired']['e2e/rag007-vs-stable/all/functional']['ties'],64)
        write(f,items[:-1]+[items[0]])
        with self.assertRaisesRegex(ValueError,'duplicate'):self.sc(p,seal,f)
        items[0]['answer']='changed';write(f,items)
        with self.assertRaisesRegex(ValueError,'content/key'):self.sc(p,seal,f)
    def test_unknown_not_divergence_and_zero_call_eligible(self):
        for r in self.rows:
            if r['arm']!='stable':r.update(visible_context=None,visible_context_sha256=None)
        self.save();plan,_=diagnostic_plan(self.m,self.run,{'q0','q1'},'x');self.assertEqual(plan['ids'],[])
        self.rows[0].update(raw=None,calls=0,actual_calls=0,prompt=None,prompt_sha256=None,model=None);self.save();plan,_=diagnostic_plan(self.m,self.run,{'q0','q1'},'x');self.assertEqual(plan['ids'],['q0'])
    def test_fixed_subsets_1_through_16(self):
        for count in range(1,17):
            with self.subTest(count=count):
                ids=[q['id'] for q in self.questions[:count]];plan=self.p/f'plan{count}.json';write(plan,dict(ids=ids,parent_rows_sha256=sha(self.run/'rows.jsonl'),parent_report_sha256=sha(self.run/'report.json'),protocol_sha256=sha(PROTOCOL),review_sha256='fixture'))
                fixed=self.p/f'fixed{count}';fixed.mkdir();rows=[]
                for i in ids:
                    stable=next(r for r in self.rows if r['id']==i and r['arm']=='stable');ctx=stable['visible_context'];append(fixed/'fixed_contexts.jsonl',dict(id=i,context=ctx,hits=stable['retrieval'][0]['hits']))
                    for a in ARMS:
                        prompt=stable['prompt'] if a=='stable' else 'fixed '+a+' '+ctx
                        rows.append(dict(stable,mode='fixed',arm=a,actual_calls=0 if a=='stable' else 1,reused_e2e_raw=a=='stable',prompt=prompt,prompt_sha256=digest(prompt)))
                self.save(fixed,rows,'fixed',ids,self.run,plan);p,seal=self.mkpacket(fixed,f'packet{count}',self.run,plan);f,_=self.fill(p);r=self.sc(p,seal,f,fixed,self.run,plan);self.assertEqual(r['results']['fixed/stable/all']['functional']['n'],count);self.assertEqual(r['performance']['fixed/stable']['generation_calls'],0)
    def test_raw_after_final_error_all_64_available(self):
        self.rows[0].update(status='error',final=None);self.save();p,seal=self.mkpacket();f,_=self.fill(p);o=self.sc(p,seal,f);x=o['results']['e2e/legacy/all'];self.assertEqual(x['functional']['raw_denominator'],64);self.assertEqual(x['functional']['raw'],64);self.assertEqual(x['functional']['final'],63)
    def test_sealed_trace_and_coverage_tampering(self):
        p,seal=self.mkpacket();f,_=self.fill(p);r=self.run/'index_legacy.jsonl';old=r.read_bytes();r.write_bytes(old+b'\n')
        with self.assertRaisesRegex(ValueError,'Review run mismatch'):self.sc(p,seal,f)
        r.write_bytes(old);cov=p/'coverage_literal.json';old=cov.read_bytes();cov.write_bytes(old+b' ')
        with self.assertRaisesRegex(ValueError,'seal mismatch'):self.sc(p,seal,f)
        cov.write_bytes(old);blind=p/'blind.json';items=json.loads(blind.read_text());write(blind,list(reversed(items)))
        with self.assertRaisesRegex(ValueError,'seal mismatch'):self.sc(p,seal,f)
    def test_rows_order_sealed(self):
        p,seal=self.mkpacket();f,_=self.fill(p);self.save(rows=list(reversed(self.rows)))
        with self.assertRaisesRegex(ValueError,'Review run mismatch'):self.sc(p,seal,f)
    def test_native_flags_and_gate_metric_by_groups(self):
        p,seal=self.mkpacket();f,items=self.fill(p);key=json.loads((p/'key_KEEP_SEPARATE.json').read_text());v=next(v for v in items if key[v['review_id']]==dict(id='q0',mode='e2e',arm='rag007',view='final'));v['uncertainty_correct']=False;write(f,items);o=self.sc(p,seal,f);x=o['results']['e2e/rag007/all'];self.assertEqual(x['functional']['final'],63);self.assertEqual(x['gate_accepted_nonfunctional'],1);self.assertEqual(o['results']['e2e/rag007/cluster:dossier0']['functional']['n'],8);self.assertEqual(o['results']['e2e/rag007/answerability:partial']['functional']['n'],16)

if __name__=='__main__':unittest.main()
