import hashlib
import json
import unittest
from research_flow.normalization import expression_fields, excerpt_fact, EXECUTION_POLICY, validate_variant_fields
from research_flow.live import build_audit_input
from research_flow.model import ModelError


class NormalizationTests(unittest.TestCase):
    def test_field_roles_preserve_group_identity_and_named_arguments(self):
        self.assertEqual(expression_fields('group_rank(ts_delta(x,5),industry)'),
                         {'data_fields':['x'],'group_fields':['industry'],'all_identifiers':['industry','x']})
        self.assertEqual(expression_fields('winsorize(x,std=4)')['data_fields'], ['x'])

    def test_program_facts_do_not_rewrite_research_limits(self):
        proposal={'known_limits':['研究时未提供映射；正文未知'],
                  'program_facts':{'generated_after_research':True},'forum_comparisons':[]}
        audit=json.loads(build_audit_input({},proposal))
        self.assertEqual(audit['research']['known_limits'],proposal['known_limits'])
        self.assertEqual(audit['original_input']['execution_policy'],EXECUTION_POLICY)
        self.assertTrue(audit['research']['program_facts']['generated_after_research'])

    def test_formula_excerpt_hash_and_scope(self):
        expr='group_rank(ts_delta(x,20),industry)'
        fact=excerpt_fact(expr)
        self.assertEqual(fact['provided_excerpt_sha256'],hashlib.sha256(fact['body_excerpt'].encode()).hexdigest())
        self.assertIn('not_complete_post',fact['body_scope'])

    def test_audit_hash_binds_actual_utf8_excerpt(self):
        data=json.loads(build_audit_input({'forum_references':[{'body_excerpt':'中文'*800}]},{}))
        ref=data['original_input']['forum_references'][0]
        self.assertEqual(ref['provided_excerpt_sha256'],hashlib.sha256(ref['body_excerpt'].encode()).hexdigest())
        self.assertNotEqual(ref['provided_excerpt_sha256'],ref['source_excerpt_sha256'])

    def test_oversized_essential_evidence_fails_closed(self):
        with self.assertRaises(ModelError):
            build_audit_input({'relevant_rule_clauses':['中'*20000]}, {})

    def test_missing_or_inaccurate_variant_declaration_is_rejected(self):
        for fields in (None, [], ['other']):
            with self.assertRaises(ValueError):
                validate_variant_fields({'expr':'group_rank(x,industry)','fields':fields})
        result=validate_variant_fields({'expr':'group_rank(x,industry)','fields':['x']})
        self.assertEqual(result['group_declarations_omitted'],['industry'])
