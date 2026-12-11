PROFILE = {'title':'白桦电务·公开电价适用查询','direction':'季节和资格约束下的可订阅电价检索',
           'object':'合作供电区公开电价方案及住户资格', 'outcome':'附当期适用、试算金额与可续跟踪版号的电价建议',
           'summary':'白桦合作电网的 8 名客服负责住宅和小铺电价咨询。季节别称、供电区和表型会改变可用方案，旧收藏只增加同类排序机会。',
           'workflow':['08:00 校对寒期档和供电区目录。','08:30 录入月度峰平谷电量查询。','08:45 查看用户已跟踪版次。',
                       '09:15 供应商停止受理原价卡。','09:20 旧跟踪即使保留也不会把停投卡带回。','10:00 按新价卡和通告号继续订阅。']}
POLICY = {'aliases': {'寒期':'winter','取暖季':'winter','热期':'summer','winter':'winter','summer':'summer','全期':'all'},
          'preferences_points':120}
OTHER_POLICY = dict(POLICY,preferences_points=30)
RECORDS = [
    {'id':'RATE-W1','kind':'rate','title':'北片冬日电采暖','supplier':'north-power','zone':'north','meter':['smart'],
     'usage':['home'],'season':'winter','months':[[11,2]],'start':'2026-01-01','end':'2028-01-01','revision':4,
     'status':'open','charge':700,'milli_cents':[78000,52000,26000],'notice':'电价函 11-A'},
    {'id':'RATE-W2','kind':'rate','title':'北片冬季住户费率','supplier':'white-grid','zone':'north','meter':['smart','basic'],
     'usage':['home'],'season':'winter','months':[[10,3]],'start':'2026-10-01','end':'2027-04-01','revision':2,
     'status':'open','charge':620,'milli_cents':[80000,56000,37000],'notice':'白桦公告 12-B'},
    {'id':'RATE-BASE','kind':'rate','title':'北片全年商铺','supplier':'north-power','zone':'north','meter':['smart','basic'],
     'usage':['shop'],'season':'all','months':[[1,12]],'start':'2026-01-01','end':'2028-01-01','revision':1,
     'status':'open','charge':1000,'milli_cents':[90000,78000,66000],'notice':'电价函 00-C'},
    {'id':'SUB-01','kind':'subscription','owner':'demo-viewer','rate':'RATE-W1','revision':4,'status':'watching'},
]
Q = {'text':'取暖季','zone':'north','meter':'smart','usage':'home','day':'2026-12-09','kwh':[80,55,130]}
DEMOS = [(Q,'RATE-W1'),(dict(Q,meter='basic'),'RATE-W2'),(dict(Q,text='全期',usage='shop'),'RATE-BASE'),
         (dict(Q,day='2027-07-01'),None)]
COMMANDS = {'withdraw_rate':'登记录入停投日期与通告，旧偏好和资格不会让失效的价卡入列。',
            'follow_rate':'只为当期可用的价卡建立跟踪标记。'}
VIEWER_COMMANDS = {'follow_rate'}
PUBLISHER_COMMANDS = {'withdraw_rate'}
