import json,tempfile,unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.live import perform_audit,execution_guard_contract
class PartitionAuditTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-partition-'));self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
 def test_research_contract_has_no_user_operator_bans(self):
  contract=execution_guard_contract();self.assertEqual(contract['banned_operators'],[]);self.assertEqual(contract['max_operator_calls'],64)
 def test_oversized_batch_is_all_reviewed_without_dropping_rules(self):
  ctx={'relevant_rule_clauses':[{'text':'R'*24000}]};p={'claims_tested':False,'summary':'two variants','known_limits':['untested'],'proposal':{'baseline_expr':'rank(f)','variants':[{'expr':'ts_mean(f,20)','mechanism':'M'*4000},{'expr':'ts_delta(f,5)','mechanism':'N'*4000}]}}
  calls=[]
  class Client:
   def complete(self,system,prompt,max_tokens=1000):
    self.assertion=None;d=json.loads(prompt);calls.append(d)
    if len(prompt.encode())>32000:raise AssertionError('oversized worker')
    if d['original_input']['relevant_rule_clauses']!=ctx['relevant_rule_clauses']:raise AssertionError('rules dropped')
    return {'data':{'approve':len(calls)==1,'checks':{'evidence':True,'scope':True,'rules':True},'note':'scoped only'},'transport_verified':True,'usage':{}}
  r=perform_audit(self.s,Client(),self.root/'round',ctx,p)
  self.assertEqual(len(calls),2);self.assertTrue(all(len(c['research']['proposal']['variants'])==1 for c in calls));self.assertFalse(r['data']['approve'])
  bundle=json.loads((self.root/'round/audit_input.json').read_text());self.assertEqual(bundle['research']['proposal'],p['proposal']);self.assertEqual(len(bundle['parts']),2)
  self.s.check_evidence(r['extra_evidence'])

 def test_review_headroom_is_scoped_and_retains_all_rules(self):
  from unittest.mock import patch
  from research_flow.model import CodexClient
  client=CodexClient(self.root/'worker')
  context={'relevant_rule_clauses':[{'text':'R'*27000}]}
  proposal={'claims_tested':False,'summary':'untested','proposal':{'baseline_expr':'rank(f)','variants':[{'expr':'ts_mean(f,20)','mechanism':'M'*5000},{'expr':'ts_delta(f,5)','mechanism':'N'*5000}]}}
  seen=[]
  def complete(worker,system,prompt,*args):
   seen.append((worker.max_prompt_bytes,len(prompt.encode())))
   self.assertLessEqual(len(prompt.encode()),36000)
   self.assertEqual(json.loads(prompt)['original_input']['relevant_rule_clauses'],context['relevant_rule_clauses'])
   return {'data':{'approve':True,'checks':{'evidence':True,'scope':True,'rules':True},'note':'unverified research'},'transport_verified':True}
  with patch.object(CodexClient,'complete',complete):r=perform_audit(self.s,client,self.root/'review',context,proposal)
  self.assertEqual(client.max_prompt_bytes,32000)
  self.assertEqual(len(seen),2);self.assertTrue(all(limit==36000 for limit,size in seen));self.assertTrue(r['data']['approve'])
  with self.assertRaises(ValueError):CodexClient(self.root/'too-large',max_prompt_bytes=36001)

if __name__=='__main__':unittest.main()
