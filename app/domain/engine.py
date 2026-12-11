from collections import Counter

from .eligibility import bill, disqualified, key, local_day, normalized, quantity, request_loads


def evaluate(query,records,policy,context):
    day=local_day(query.get('day'))
    zone=key(query.get('zone'),'供电区')
    meter=key(query.get('meter'),'计费表')
    usage=key(query.get('usage'),'用电用途')
    loads=request_loads(query.get('kwh'))
    term=normalized(query.get('text',''))
    season=policy['aliases'].get(term)
    subscriptions={(row['rate'],row['revision']) for row in records if row.get('kind')=='subscription' and
                   row['status']=='watching' and row['owner']==context['actor']}
    items,reasons=[],Counter()
    bonus=quantity(policy['preferences_points'],'跟踪权重',0,10000)
    for row in records:
        if row.get('kind')!='rate':
            continue
        if term and ((season and row['season']!=season) or (not season and term not in normalized(row['title']))):
            continue
        why=disqualified(row,zone,meter,usage,day)
        if why:
            reasons[why]+=1
            continue
        watched=(row['id'],row['revision']) in subscriptions
        estimate=bill(row,loads)
        items.append({'id':row['id'],'title':row['title'],'watching':watched,'preview_cents':estimate,
                      'priority_cost':estimate-(bonus if watched else 0),'season':row['season'],
                      'notice':row['notice'],'revision':row['revision'],'withdraw_on':row.get('withdraw_on')})
    items.sort(key=lambda row:(row['priority_cost'],row['preview_cents'],row['id']))
    return {'items':items,'excluded':dict(reasons),'day':day.isoformat(),'season':season,'zones':[zone]}
