"""Synthetic adversarial regressions from ANA-0008. No private gold or model."""
import json, unittest
from pathlib import Path
from qualification import ARMS, PROTOCOL, Capture, append, digest, sha, write, load, read_rows
from review import covered, validated_run, parent_parity
import test_ana006

class Ana008(unittest.TestCase):
    # Reuse fixture methods, not inherited tests.
    setUp=test_ana006.Ana006.setUp
    save=test_ana006.Ana006.save
    mkpacket=test_ana006.Ana006.mkpacket
    fill=test_ana006.Ana006.fill
    sc=test_ana006.Ana006.sc
    def fixed(self):
        # Two arms share the same actual E2E context in this fixture.
        stable=self.rows[1];r=self.rows[2];r.update(visible_context=stable['visible_context'],visible_context_sha256=stable['visible_context_sha256']);r['prompt']='P rag007 '+r['visible_context'];r['prompt_sha256']=digest(r['prompt']);self.save()
        ids=['q0']; plan=self.p/'plan.json';write(plan,dict(ids=ids,parent_rows_sha256=sha(self.run/'rows.jsonl'),parent_report_sha256=sha(self.run/'report.json'),protocol_sha256=sha(PROTOCOL),review_sha256='fixture'))
        f=self.p/'fixed';f.mkdir(); stable=self.rows[1];ctx=stable['visible_context'];append(f/'fixed_contexts.jsonl',dict(id='q0',context=ctx,hits=stable['retrieval'][0]['hits']))
        rows=[]
        for a in ARMS:
            parent=next(r for r in self.rows if r['id']=='q0' and r['arm']==a)
            reuse=parent['visible_context']==ctx
            p=parent['prompt'] if reuse else 'fixed '+a+' '+ctx
            rows.append(dict(parent,mode='fixed',visible_context=ctx,visible_context_sha256=digest(ctx),prompt=p,prompt_sha256=digest(p),actual_calls=0 if reuse else 1,reused_e2e_raw=reuse))
        self.save(f,rows,'fixed',ids,self.run,plan);return f,rows,plan
    def test_authentic_fixed_replay(self):
        f,rows,p=self.fixed();validated_run(self.bundle,f,self.run,p)
        self.assertEqual(sum(r['actual_calls'] for r in rows),1)
    def test_forged_replay_fields_rejected_before_seal(self):
        f,rows,p=self.fixed();original=dict(rows[1])
        for field,value in [('raw','altered'),('prompt','altered'),('prompt_sha256','0'*64),('model','altered'),('visible_context',None),('actual_calls',1)]:
            with self.subTest(field=field):
                rows[1]=dict(original,**{field:value});self.save(f,rows,'fixed',['q0'],self.run,p)
                with self.assertRaises(ValueError):validated_run(self.bundle,f,self.run,p)
    def test_replay_flag_and_e2e_actual_counts(self):
        original=dict(self.rows[0])
        for changes in (dict(actual_calls=0),dict(actual_calls=0,reused_e2e_raw=True),dict(reused_e2e_raw=True),dict(actual_calls=False),dict(calls=2)):
            with self.subTest(changes=changes):
                self.rows[0]=dict(original,**changes);self.save()
                with self.assertRaises(ValueError):self.mkpacket()
    def test_redundant_nonstable_fixed_call_rejected(self):
        f,rows,p=self.fixed();rows[2].update(actual_calls=1,reused_e2e_raw=False);self.save(f,rows,'fixed',['q0'],self.run,p)
        with self.assertRaisesRegex(ValueError,'Redundant'):validated_run(self.bundle,f,self.run,p)
    def test_legitimate_stable_blocked_and_before_call(self):
        f,rows,p=self.fixed();r=rows[1];r.update(status='error',prompt='mismatch',prompt_sha256=digest('mismatch'),raw=None,final=None,actual_calls=0,reused_e2e_raw=False,dispatch_blocked='stable_prompt_mismatch');self.save(f,rows,'fixed',['q0'],self.run,p);validated_run(self.bundle,f,self.run,p)
        r.update(calls=0,prompt=None,prompt_sha256=None,model=None,dispatch_blocked=None);self.save(f,rows,'fixed',['q0'],self.run,p);validated_run(self.bundle,f,self.run,p)
    def test_parent_runtime_and_receipt_parity(self):
        f,rows,p=self.fixed();original=load(f/'report.json')
        for k in ('seed','temperature','context_size','max_tokens','actual_device','model_pin','e5_files','runtime_pin','backend_config','device'):
            with self.subTest(field=k):
                report=dict(original,**{k:'changed'});write(f/'report.json',report)
                with self.assertRaisesRegex(ValueError,'runtime differs'):validated_run(self.bundle,f,self.run,p)
        for k in ('e5_files','merged_manifest_sha256','pins_sha256','transport_sha256','public_archive_sha256'):
            with self.subTest(field=k):
                report=dict(original,receipt=dict(original['receipt'],**{k:'changed'}));write(f/'report.json',report)
                with self.assertRaisesRegex(ValueError,'receipt differs'):validated_run(self.bundle,f,self.run,p)
    def test_whitespace_not_reviewable_and_denominators(self):
        self.rows[0].update(status='error',final=None)
        self.rows[3].update(raw=None,calls=0,actual_calls=0,prompt=None,prompt_sha256=None,model=None)
        self.rows[6].update(raw=' \t\r\n\u00a0',final='  ')
        self.save();p,seal=self.mkpacket();r,_=self.fill(p);o=self.sc(p,seal,r);x=o['results']['e2e/legacy/all'];self.assertEqual(x['functional']['raw_denominator'],62);self.assertEqual(x['functional']['raw'],62);self.assertEqual(x['functional']['final'],62);self.assertEqual(x['functional']['n'],64);self.assertEqual(x['missing_raw'],2);self.assertEqual(x['missing_final'],2);self.assertEqual(x['blank_raw'],1);self.assertEqual(x['blank_final'],1);self.assertEqual(x['functional']['raw_correct_runtime_error'],1)
        self.assertFalse(any(not v['answer'].strip() for v in load(p/'blind.json')))
    def test_blank_backend_not_retried(self):
        class Fake:
            def generate_stream(self,*a,**kw):return ' \n'
        c=Capture();c.backend=Fake()
        with self.assertRaisesRegex(RuntimeError,'Empty generation'):c.generate('P','M')
        self.assertEqual((c.calls,c.actual_calls),(1,1))
        with self.assertRaisesRegex(RuntimeError,'Second'):c.generate('P','M')
    def test_exact_native_literal_case_page_whitespace(self):
        e=dict(source='sub/a.txt',page=None,passage='Evidenza È esatta')
        docs={'sub/a.txt':'hash'}
        for text,page,source,verified,expected in [('Evidenza\tÈ\n esatta',None,'sub/a.txt',True,True),('evidenza È esatta',None,'sub/a.txt',True,False),('Evidenza È esatta',1,'sub/a.txt',True,False),('Evidenza È esatta',None,'other/a.txt',True,False),('Evidenza È esatta',None,'a.txt',True,True),('Evidenza È esatta',None,'a.txt',False,False)]:
            with self.subTest(text=text,page=page,source=source):self.assertEqual(covered(e,[dict(source=source,page=page,text=text,verified=verified)],True,docs),expected)
        self.assertFalse(covered(e,[dict(source='a.txt',page=None,text=e['passage'])],documents={'sub/a.txt':'x','other/a.txt':'y'}))
        self.assertIsNone(covered(e,None,documents=docs));self.assertFalse(covered(e,[],documents=docs))
if __name__=='__main__':unittest.main()
