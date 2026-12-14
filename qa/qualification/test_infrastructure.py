import hashlib,json,tempfile,unittest,zipfile,subprocess,sys
from pathlib import Path
from qualification import Capture,sealed,sha,write,append,ARMS,PROTOCOL,stage_plan,observed_context,authorize,digest
from review import packet,score,diagnostic_plan
from transport import adapt,verify_public_archive
from export_ana import export

class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.bundle=self.root/'bundle';self.bundle.mkdir();docs=self.bundle/'documents';docs.mkdir();self.doc=docs/'example.txt';self.doc.write_text('The fixture is a protocol test only.')
        self.m=dict(dataset_id='test-only',split='qualification',provenance='unit test: not actual qualification',documents={'example.txt':sha(self.doc)},questions=[dict(id='x',question='Test?')]);write(self.bundle/'input.json',self.m)
    def test_seal(self):
        self.assertEqual(sealed(self.bundle)[0],self.m);self.doc.write_text('changed')
        with self.assertRaises(ValueError):sealed(self.bundle)
    def test_gold_leakage_rejected(self):
        for k in ('answer','group','rubric'):
            self.m['questions'][0][k]='secret';write(self.bundle/'input.json',self.m)
            with self.assertRaises(ValueError):sealed(self.bundle)
            del self.m['questions'][0][k]
    def test_extra_file_rejected(self):
        (self.bundle/'documents'/'extra.txt').write_text('extra')
        with self.assertRaises(ValueError):sealed(self.bundle)
    def test_gold_file_in_runner_bundle_rejected(self):
        (self.bundle/'gold.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'Unexpected public'):sealed(self.bundle)
    def test_duplicate_question_rejected(self):
        self.m['questions']*=2;write(self.bundle/'input.json',self.m)
        with self.assertRaises(ValueError):sealed(self.bundle)
    def test_capture_blocked_without_backend(self):
        with self.assertRaises(RuntimeError):Capture().generate('test')
    def test_second_call_blocked_without_invoking_backend(self):
        c=Capture();c.backend=object();c.calls=1
        with self.assertRaisesRegex(RuntimeError,'Second'):c.generate('test')
        self.assertTrue(c.violation)
    def test_reuse_identical_prompt_without_model_call(self):
        c=Capture();c.backend=object();c.replay=dict(status='ok',prompt='P',model='M',raw='R')
        self.assertEqual(c.generate('P','M'),'R');self.assertEqual(c.actual_calls,0);self.assertEqual(c.calls,1);self.assertTrue(c.reused)
        c.reset();c.replay=dict(status='error',prompt='P',model='M',raw=None)
        with self.assertRaisesRegex(RuntimeError,'not retried'):c.generate('P','M')
        self.assertEqual(c.actual_calls,0)
    def test_stable_replay_mismatch_blocks_new_call(self):
        c=Capture();c.backend=object();c.require_reuse=True;c.replay=dict(status='ok',prompt='P',model='M',raw='R')
        with self.assertRaisesRegex(RuntimeError,'no redundant call'):c.generate('Q','M')
        self.assertEqual(c.actual_calls,0)
    def test_new_prompt_one_call(self):
        class Fake:
            def generate_stream(self,prompt,model,**kw):return 'fake test only'
        c=Capture();c.backend=Fake();c.replay=dict(status='ok',prompt='P',model='M',raw='R')
        self.assertEqual(c.generate('Q','M'),'fake test only');self.assertEqual(c.actual_calls,1);self.assertFalse(c.reused)
    def test_context_observed_not_guessed(self):
        ctx='[{"text":"abc"}]';p='Rules\n'+ctx+'\n\nDOMANDA_UTENTE:\nTest?'
        self.assertEqual(observed_context([ctx],p),ctx);self.assertIsNone(observed_context([ctx],None));self.assertIsNone(observed_context([ctx],'other '+ctx));self.assertIsNone(observed_context([ctx],'question'))
    def make_archive(self,extra=None):
        # Same public schema and inventory counts as the report, entirely artificial bytes.
        qs=[dict(id=f'Z{i:02}',question=f'Fictional test {i} à?') for i in reversed(range(64))]
        entries={'questions.json':json.dumps(qs,ensure_ascii=False,indent=2).encode(),'README.md':b'fixture only'}
        entries.update({f'corpus/sub/doc{i:02}.{"txt" if i<32 else "pdf" if i<40 else "docx"}':f'Fake transport bytes {i}\r\n'.encode() for i in range(48)})
        if extra:entries.update(extra)
        z=self.root/'public.zip'
        with zipfile.ZipFile(z,'w') as f:
            for k,v in entries.items():f.writestr(k,v)
            f.writestr('SHA256SUMS.txt',''.join(f'{hashlib.sha256(v).hexdigest()}  {k}\n' for k,v in entries.items()))
        return z,qs
    def test_lossless_public_transport(self):
        z,qs=self.make_archive();h=sha(z);b=adapt(z,self.root/'stage',expected_sha=h);m,_=sealed(b)
        self.assertEqual(m['questions'],qs);self.assertEqual(len(m['documents']),48);self.assertEqual(len(stage_plan(m,'e2e')),64)
        with zipfile.ZipFile(z) as f:self.assertEqual((b/'questions.original.json').read_bytes(),f.read('questions.json'))
        self.assertTrue(verify_public_archive(z,b,expected_sha=h));self.assertEqual(sha(z),h)
        self.assertFalse(any('group' in q for q in m['questions']))
        result=subprocess.run([sys.executable,str(PROTOCOL.with_name('qualification.py')),'prepare','--bundle',str(b),'--out',str(self.root/'preflight')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr);pre=json.loads((self.root/'preflight/preflight.json').read_text());self.assertEqual(pre['planned_rows'],192);self.assertNotIn('groups',pre);self.assertFalse(pre['real_inference'])
        (b/'questions.original.json').write_text('[]')
        with self.assertRaises(ValueError):sealed(b)
    def test_transport_rejects_bad_seal(self):
        z,_=self.make_archive()
        with self.assertRaisesRegex(ValueError,'seal'):adapt(z,self.root/'stage')
    def test_transport_rejects_traversal(self):
        z,_=self.make_archive({'corpus/../bad.txt':b'bad'})
        with self.assertRaisesRegex(ValueError,'Unsafe path'):adapt(z,self.root/'stage',expected_sha=sha(z))
    def test_transport_rejects_group(self):
        z,_=self.make_archive({'questions.json':b'[{"id":"x","question":"?","group":"direct"}]'})
        with self.assertRaisesRegex(ValueError,'id/question'):adapt(z,self.root/'stage',expected_sha=sha(z))
    def test_simulation_not_authorized(self):
        r=self.root/'receipt.json';write(r,{})
        with self.assertRaisesRegex(ValueError,'simulation'):authorize(self.root,r,PROTOCOL.with_name('merge_report.json'),'x','cpu',self.bundle,'e2e')
    def test_fixed_cannot_start_without_parent(self):
        with self.assertRaises(ValueError):stage_plan(self.m,'fixed')
    def make_run(self):
        run=self.root/'run';run.mkdir();h=sealed(self.bundle)[1];gold=self.root/'gold.json';write(gold,dict(input_sha256=h,cases={'x':dict(group='direct',required_evidence=[],rubric='unit test only')}));write(run/'report.json',dict(input_sha256=h,transport_sha256=None,protocol_sha256=sha(PROTOCOL),stage='e2e',selected_ids=['x'],complete=True,planned=3,rows=3,generation_calls=3,logical_calls=3,runtime_errors=0,reused_e2e_rows=0,receipt=dict(gold_sha256=sha(gold))))
        for arm in ARMS:
            ctx='[{"text":"stable"}]' if arm!='legacy' else '[{"text":"other"}]'
            append(run/'rows.jsonl',dict(id='x',mode='e2e',arm=arm,status='ok',calls=1,actual_calls=1,raw='test',final='test',prompt='P '+arm+' '+ctx,prompt_sha256=digest('P '+arm+' '+ctx),model='fixture-model',reused_e2e_raw=False,visible_context=ctx,visible_context_sha256=digest(ctx),contexts=[ctx],retrieval=[dict(hits=[],seconds=0.1)],elapsed_s=1,trace={}))
        return run,gold
    def test_paired_aggregation_fixture_only(self):
        run,gold=self.make_run();p=self.root/'review';seal=packet(self.bundle,run,gold,p,projection_sha=sha(gold));items=json.loads((p/'blind.json').read_text());key=json.loads((p/'key_KEEP_SEPARATE.json').read_text())
        for r in items:
            good=key[r['review_id']]['arm']!='legacy';r.update(functional=good,rigorous=good,correct=good,complete=good,supported=good,citations_correct=good,uncertainty_correct=good,strict_details=good,false_claim=not good,appropriate_abstention=False,unwarranted_abstention=False,unsafe_acceptance=not good,notes='artificial test label')
        reviewed=self.root/'reviewed.json';write(reviewed,items);out=self.root/'scores.json';plan=self.root/'plan.json';score(self.bundle,run,p,reviewed,out,plan,gold=gold,projection_sha=sha(gold),packet_sha=seal,review_sha=sha(reviewed));result=json.loads(out.read_text());self.assertEqual(result['paired']['e2e/rag007-vs-legacy/all/functional']['wins'],1);self.assertEqual(result['paired']['e2e/rag007-vs-stable/all/functional']['ties'],1);self.assertNotIn('fixed/rag007/all',result['results']);self.assertEqual(stage_plan(self.m,'fixed',run,plan),['x']);self.assertNotIn('group',plan.read_text())
        items[0]['functional']=None;write(reviewed,items)
        with self.assertRaises(ValueError):score(self.bundle,run,p,reviewed,out,gold=gold,projection_sha=sha(gold),packet_sha=seal,review_sha=sha(reviewed))
        append(run/'rows.jsonl',{});
        with self.assertRaisesRegex(ValueError,'parent/plan'):stage_plan(self.m,'fixed',run,plan)
    def test_diagnostic_no_failure_no_rerun(self):
        run,_=self.make_run();plan,reason=diagnostic_plan(self.m,run,set(),'review-hash');self.assertEqual(plan['ids'],[]);self.assertEqual(reason['x'],'all_rigorous')
    def test_diagnostic_selection_cap_and_order(self):
        run=self.root/'run';run.mkdir();qs=[dict(id=str(i),question='test') for i in reversed(range(20))];write(run/'report.json',dict(stage='e2e',complete=True));
        for q in qs:
            for a in ARMS:append(run/'rows.jsonl',dict(id=q['id'],arm=a,status='ok',calls=1,raw='raw',final='final',visible_context='[1]' if a=='stable' else '[2]',retrieval=[{}]))
        plan,_=diagnostic_plan(dict(questions=qs),run,{q['id'] for q in qs},'review-hash');self.assertEqual(plan['ids'],[q['id'] for q in qs[:16]])
    def test_export_null_for_unobserved(self):
        run,_=self.make_run(); rows=[json.loads(l) for l in (run/'rows.jsonl').read_text().splitlines()];rows[0].update(visible_context=None,retrieval=[],reused_e2e_raw=False);rows[1]['reused_e2e_raw']=False;rows[2]['reused_e2e_raw']=False;(run/'rows.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows));out=self.root/'export';export(run,out);r=json.loads((out/'observations.jsonl').read_text().splitlines()[0]);self.assertIsNone(r['visible_context']);self.assertIsNone(r['gate_accepted']);self.assertIsNone(r['hits']);self.assertNotIn('group',r)
if __name__=='__main__':unittest.main()
