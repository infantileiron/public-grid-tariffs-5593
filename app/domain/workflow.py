from .eligibility import key, local_day, normalized, quantity
from .engine import evaluate


def withdraw(payload,records):
    name=key(payload.get('rate'),'价卡')
    row=next((row for row in records if row.get('kind')=='rate' and row['id']==name),None)
    number=quantity(payload.get('revision'),'价卡修订',1,10_000_000)
    if row is None or row['revision']!=number or row.get('withdraw_on'):
        raise ValueError('价卡已经停投或版次已更新')
    day=local_day(payload.get('day'))
    if not local_day(row['start'])<=day<local_day(row['end']):
        raise ValueError('停投日需要位于原受理期内')
    notice=normalized(payload.get('notice'))
    if not notice or any(normalized(row.get('notice',''))==notice for row in records):
        raise ValueError('新通告缺失或已登记')
    result=dict(row,withdraw_on=day.isoformat(),notice=payload['notice'],revision=number+1)
    return {'changes':[result],'response':{'rate':name,'withdraw_on':result['withdraw_on'],'revision':result['revision']}}


def follow(payload,records,policy,context):
    watch=key(payload.get('watch'),'跟踪号')
    name=key(payload.get('rate'),'价卡')
    revision=quantity(payload.get('revision'),'跟踪版号',1,10_000_000)
    if any(row['id']==watch or (row.get('kind')=='subscription' and row['owner']==context['actor'] and
                               row['rate']==name and row['revision']==revision) for row in records):
        raise ValueError('价卡已有跟踪或跟踪号冲突')
    request=payload.get('eligibility')
    if not isinstance(request,dict):
        raise ValueError('跟踪前需提供当期表型与用电条件')
    items=evaluate(request,records,policy,context)['items']
    if not any(row['id']==name and row['revision']==revision for row in items):
        raise ValueError('条件不适用或价卡已经改版')
    record={'id':watch,'kind':'subscription','owner':context['actor'],'rate':name,'revision':revision,'status':'watching'}
    return {'changes':[record],'response':{'watch':watch,'rate':name,'revision':revision}}


def apply(command,payload,records,policy,context):
    if command=='withdraw_rate':
        return withdraw(payload,records)
    if command=='follow_rate':
        return follow(payload,records,policy,context)
    raise ValueError('未知电价操作')
