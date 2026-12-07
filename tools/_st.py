import json
d=json.load(open('30_runs/smart_usa_d1_ra/state.json',encoding='utf-8'))
print(list(d.keys()))
for k,v in d.items():
    if isinstance(v,dict) and v:
        print(k,'->',len(v),'| sample:',list(v.items())[0])
    elif isinstance(v,list) and v:
        print(k,'-> list',len(v),'| sample:',v[0])
