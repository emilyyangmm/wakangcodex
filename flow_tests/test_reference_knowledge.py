import json,tempfile,unittest
from pathlib import Path
from research_flow.store import Store,encode
from research_flow.reference_knowledge import attach
class ReferenceKnowledgeTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-reference-'));self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
  (self.root/'foundation').mkdir()
  (self.root/'foundation/alpha_types.md').write_text('# 类型\n\nRA / ATOM / PPAC / SA 是历史分类说明。\n')
  (self.root/'foundation/lessons.md').write_text('# 局部经验\n\ntrade_when 在某一次 ROBUST .59，因此不用。\n')
 def test_reference_classification_and_hash_bound_source(self):
  ctx={};attach(self.s,ctx,{'field':'f','settings':{'region':'USA'}},'trade_when(rank(f),rank(f),-1)',budget=5000)
  p=ctx['local_knowledge'];self.assertEqual({r['kind'] for r in p['excerpts']},{'PLATFORM_REFERENCE','REFERENCE_EXPERIENCE'})
  self.assertIn('不是用户禁令',p['limits']);self.assertFalse(p['live_verified'])
  self.s.check_evidence([r['source_evidence'] for r in p['excerpts']])
  old=p['excerpts'][0]['sha256'];(self.root/'foundation/alpha_types.md').write_text('# 类型\n\n类型资料更新。\n')
  new={};attach(self.s,new,{},'',budget=5000);self.assertNotEqual(old,new['local_knowledge']['excerpts'][0]['sha256'])
 def test_budget_does_not_drop_existing_rules_or_claim_unseen_text(self):
  ctx={'rules':'R'*29000};original=dict(ctx)
  attach(self.s,ctx,{},'',budget=32000)
  self.assertEqual(ctx['rules'],original['rules']);self.assertLessEqual(len(encode(ctx).encode()),32000)
  for r in ctx['local_knowledge']['excerpts']:self.assertIn(r['text'],Path(r['path']).read_text())
 def test_no_sources_is_explicit(self):
  (self.root/'foundation/alpha_types.md').rename(self.root/'types.saved');(self.root/'foundation/lessons.md').rename(self.root/'lessons.saved')
  ctx={};attach(self.s,ctx,{},'',budget=5000);self.assertEqual(ctx['local_knowledge']['status'],'NO_LOCAL_REFERENCE')
