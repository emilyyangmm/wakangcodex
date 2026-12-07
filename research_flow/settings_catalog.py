"""Resolve and strictly validate current official simulation setting options."""
import math
TUNABLE=frozenset(('universe','neutralization','decay','truncation','nanHandling','pasteurization','maxTrade','maxPosition'))
class SettingsCatalog:
 def __init__(self,schema):
  self.schema=schema
  self.fields=schema['actions']['POST']['settings']['children']
 def snapshot(self,settings):
  out={}
  for key in sorted(TUNABLE):
   spec=self.fields.get(key)
   if not isinstance(spec,dict):continue
   item={k:spec[k] for k in ('type','minValue','maxValue') if k in spec}
   choices=spec.get('choices')
   while isinstance(choices,dict):
    if len(choices)!=1:raise ValueError('ambiguous official dependency: '+key)
    dependency,values=next(iter(choices.items()))
    choices=values.get(str(settings.get(dependency)))
    if choices is None:raise ValueError('unsupported official dependency: '+key)
   if choices is not None:
    if not isinstance(choices,list):raise ValueError('invalid official choices: '+key)
    item['choices']=[r['value'] for r in choices]
   out[key]=item
  return out
 def validate(self,settings,keys):
  options=self.snapshot(settings)
  for key in keys:
   if key not in options:raise ValueError('unknown official setting: '+key)
   spec=options[key];value=settings.get(key);kind=spec.get('type')
   if isinstance(value,bool):raise ValueError('boolean setting not permitted: '+key)
   if kind=='integer' and type(value) is not int:raise ValueError('integer required: '+key)
   if kind in ('float','decimal','number') and (type(value) not in (int,float) or not math.isfinite(value)):raise ValueError('finite number required: '+key)
   if kind=='choice' and (not isinstance(value,(str,int,float)) or isinstance(value,float) and not math.isfinite(value)):raise ValueError('choice required: '+key)
   if 'choices' in spec and not any(type(value) is type(v) and value==v for v in spec['choices']):raise ValueError('unknown official value: '+key)
   for limit,op in [('minValue',lambda a,b:a<b),('maxValue',lambda a,b:a>b)]:
    if limit in spec and (type(value) not in (int,float) or not math.isfinite(value) or op(value,spec[limit])):raise ValueError('official range exceeded: '+key)
