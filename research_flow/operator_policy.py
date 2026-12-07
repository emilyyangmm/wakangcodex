"""User has no operator blacklist; availability is verified live by Bridge."""
import re
from tools.jobkey import tokenize,UnparseableExpression

def contract():
    return {'max_operator_calls':64,'banned_operators':[],
            'operator_availability':'必须使用当前账号实时返回且支持REGULAR的算子；历史低收益不构成禁用依据。',
            'source':'research_flow.operator_policy; user clarified no operator bans'}

def inspect(expr,max_ops=8):
    errors=[];ops=[]
    try:
        tokens=tokenize(expr);depth=0
        for i,t in enumerate(tokens):
            if t=='(':depth+=1
            if t==')':depth-=1
            if depth<0:break
        if depth:errors.append('括号不匹配')
        ops=[t for i,t in enumerate(tokens[:-1]) if re.fullmatch(r'[A-Za-z_]\w*',t) and tokens[i+1]=='(']
    except (UnparseableExpression,TypeError):errors.append('无法解析表达式')
    if len(ops)>max_ops:errors.append(f'算子数量 {len(ops)} 超过上限 {max_ops}')
    if not ops:errors.append('未识别到函数形式的算子')
    return {'expression':expr,'operators':ops,'operator_count':len(ops),'passed':not errors,'errors':errors}
