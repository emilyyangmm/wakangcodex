import json
d=json.load(open('20_batches/ra_tune_084.json',encoding='utf-8'))
print('cases:',len(d['cases']))
for c in d['cases']:
    print(' ',c['tag'],'decay=',c['settings']['decay'],'exprlen=',len(c['expr']))
    print('    ',c['expr'][:110])
