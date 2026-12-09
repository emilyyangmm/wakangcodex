"""Versioned program facts, kept separate from immutable researcher statements."""
import hashlib
import re
from tools.jobkey import tokenize

VERSION = 'research-facts-v2-double2'
GROUP_FIELDS = frozenset({'country','industry','subindustry','sector','market','exchange','currency'})
EXECUTION_POLICY = {
    'version': VERSION,
    'review_scope': '批准仅为未模拟研究存档；未知执行前提可保留，明确规则冲突必须拒绝。流程由程序合同提供，不要求自由文本逐条复述。',
    'negative_review': '每批所有 Sharpe < -1.0 的完整信号须取反，同设置重新预检、去重及预算后复评。',
    'promotion': '有效、非伪影且方向正确的一阶 Sharpe >= 1.2 且 Fitness >= 0.8 种子全部升 FULL；文稿修订次数不替代升阶。',
    'user_quality': '当前用户分层：普通RA以Sharpe>=1.58、Fitness>=1.0起筛，完成全部门禁才列可提交；Sharpe>=2且Fitness>=2为双2优选，不能再当全部候选的硬门槛。PPA不借豁免展示Fitness低于1的候选。紫色换手调优目标15%至30%，不冒充全部RA的通用硬门禁。',
    'amplification': '优先把已测有信号字段做强：每次说明保留的信息、变更结构、预期改善指标和否定条件。同设置基线对照，不退化时保留最优实测基线；失败后换假设，不能只调窗口/堆算子/常数放大。',
    'gates': ['基础指标明确全PASS且零FAIL', '绑定当前提交池的完整本地SC', '平台PC'],
    'blocked_correlation': '本地SC或PC卡住不反复重试、不据缺失读数调参，保留待核并换字段或形态。',
    'cross_region': '单区调通后核对跨区可用性。',
    'submit': '正式提交只由用户决定，程序不提交。',
}


def expression_fields(expr):
    tokens = tokenize(expr)
    identifiers = {t for i,t in enumerate(tokens)
                   if re.fullmatch(r'[A-Za-z_]\w*',t)
                   and (i+1 == len(tokens) or tokens[i+1] not in ('(', '='))
                   and t not in ('true','false','NaN')}
    groups = identifiers & GROUP_FIELDS
    return {'data_fields': sorted(identifiers-groups), 'group_fields': sorted(groups),
            'all_identifiers': sorted(identifiers)}


def excerpt_fact(text):
    return {'matched_formula': text, 'body_excerpt': text,
            'provided_excerpt_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'body_scope': 'extracted_formula_only_not_complete_post'}


def validate_variant_fields(variant):
    if not isinstance(variant,dict) or not isinstance(variant.get('expr'),str) or not variant['expr'].strip():
        raise ValueError('variant requires complete expression')
    declared=variant.get('fields')
    if not isinstance(declared,list) or not declared or not all(isinstance(f,str) and f for f in declared):
        raise ValueError('variant requires explicit declared fields')
    parsed=expression_fields(variant['expr'])
    missing=sorted(set(parsed['data_fields'])-set(declared))
    extra=sorted(set(declared)-set(parsed['all_identifiers']))
    if missing or extra:
        raise ValueError('variant field declaration mismatch: missing='+repr(missing)+'; extra='+repr(extra))
    return dict(parsed,declared_fields=declared,group_declarations_omitted=sorted(set(parsed['group_fields'])-set(declared)))


def auxiliary_group_dependencies(expr):
    """Recognize only retained numeric grouping inputs, never signal legs.

    Syntax we cannot parse stays subject to the stricter ordinary field contract.
    Native GROUP identifiers remain handled by expression_fields separately.
    """
    import ast
    grouped=set();signal=set()
    try:tree=ast.parse(expr,mode='eval')
    except (SyntaxError,TypeError):return set()
    def visit(node,in_group=False):
        if isinstance(node,ast.Call):
            name=node.func.id if isinstance(node.func,ast.Name) else None
            for i,value in enumerate(node.args):visit(value,in_group or name in ('group_rank','group_neutralize','group_zscore') and i==1)
            for key in node.keywords:visit(key.value,in_group or name in ('group_rank','group_neutralize','group_zscore') and key.arg=='group')
        elif isinstance(node,ast.Name):(grouped if in_group else signal).add(node.id)
        else:
            for child in ast.iter_child_nodes(node):visit(child,in_group)
    visit(tree)
    return (grouped-signal)&{'cap','assets'}
