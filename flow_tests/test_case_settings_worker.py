import ast
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from tools import smart_policy as P
from tools.jobkey import effective_settings, tokenize, UnparseableExpression

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(region='USA', universe='TOP3000', delay=1, instrumentType='EQUITY',
            decay=8, neutralization='SUBINDUSTRY', simulationMode='FULL')


def method(name):
    tree = ast.parse((ROOT / 'tools/smart_machine.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'SmartMachine')
    node = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = dict(P=P, effective_settings=effective_settings, json=json, re=re,
              wave=SimpleNamespace(load_blacklist=lambda: set()),
              tokenize=tokenize, UnparseableExpression=UnparseableExpression,
              BATCH_LOOSE=('decay', 'neutralization'))
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'isolated-worker', 'exec'), ns)
    return ns[name]


class CaseSettingsWorkerTests(unittest.TestCase):
    def directive(self):
        return dict(op='inject', dataset='ds', field='f', exprs=['rank(f)', 'ts_delta(f,5)'],
                    settings=dict(BASE), case_settings=[dict(BASE), dict(BASE, universe='TOP1000',
                    neutralization='STATISTICAL', decay=4)], case_roles=['control', 'variant'],
                    baseline_expr='rank(f)', research_control=dict(expr='rank(f)', settings=dict(BASE)))

    def inject(self, directive):
        captured = {}
        family = dict(id='family')
        def opened(*args, **kwargs):
            captured.update(kwargs)
            return family
        machine = SimpleNamespace(settings=dict(BASE), ai={'exclude_fields': {}},
                    _dataset_fields=lambda _: [], _open_family=opened, _event=lambda *a, **kw: None)
        return method('_inject')(machine, directive), captured, family

    def test_per_case_settings_and_roles_preserved(self):
        d = self.directive()
        error, captured, family = self.inject(d)
        self.assertIsNone(error)
        self.assertEqual([c['settings'] for c in captured['cases']], d['case_settings'])
        self.assertEqual([c['control'] for c in captured['cases']], [True, False])
        self.assertEqual(family['research_control'], d['research_control'])
        self.assertEqual(d['settings'], BASE)

    def test_overrides_merge_and_full_is_forced(self):
        d = self.directive(); d['case_settings'] = [{}, {'decay': 4, 'simulationMode': 'FAST'}]
        error, captured, _ = self.inject(d)
        self.assertIsNone(error)
        self.assertEqual(captured['cases'][1]['settings'], dict(BASE, decay=4))

    def test_case_settings_shape_and_scope_fail_before_open(self):
        for invalid in (None, {}, [], [{}, None], [{}, []], [{}, {'region': 'ASI'}],
                        [{}, {'delay': 0}], [{}, {'delay': True}], [{}, {'instrumentType': 'FUTURE'}]):
            with self.subTest(value=invalid):
                d = self.directive(); d['case_settings'] = invalid
                self.assertIsInstance(P.validate_directive(d), str)
                error, captured, _ = self.inject(d)
                self.assertIsInstance(error, str); self.assertFalse(captured)

    def test_global_scope_cannot_escape_parent(self):
        for key, value in [('region', 'ASI'), ('delay', 0), ('instrumentType', 'FUTURE')]:
            d = self.directive(); d['settings'][key] = value
            error, captured, _ = self.inject(d)
            self.assertIsInstance(error, str); self.assertFalse(captured)

    def test_old_format_still_works(self):
        d = self.directive(); d.pop('case_settings')
        self.assertIsNone(P.validate_directive(d))
        error, captured, _ = self.inject(d)
        self.assertIsNone(error)
        self.assertTrue(all(c['settings']['universe'] == 'TOP3000' for c in captured['cases']))

    def test_different_effective_settings_have_distinct_batch_keys(self):
        m = SimpleNamespace(state={})
        key = method('_compat_key')
        first = key(m, {'settings': BASE})
        for settings in [dict(BASE, decay=4), dict(BASE, neutralization='STATISTICAL'),
                         dict(BASE, universe='TOP1000')]:
            self.assertNotEqual(first, key(m, {'settings': settings}))

    def test_free_qualification_bound_to_loaded_scope(self):
        m = SimpleNamespace(settings=dict(BASE), free_set={'f'})
        free = method('_is_free_expr')
        self.assertTrue(free(m, 'rank(f)', dict(BASE)))
        self.assertFalse(free(m, 'rank(f)', dict(BASE, universe='TOP1000')))
        self.assertTrue(free(m, 'rank(f)', dict(BASE, decay=4)))


    def test_controlled_experiment_flag_reaches_family_and_cases(self):
        d=self.directive();d['research_experiment']=True
        error,captured,family=self.inject(d)
        self.assertIsNone(error)
        self.assertTrue(family['research_experiment'])
        self.assertTrue(all(c['research_experiment'] for c in captured['cases']))
