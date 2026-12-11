from datetime import date
import re
import unicodedata


KEY = re.compile(r'[^\W_][\w-]{0,49}\Z',re.ASCII)


def key(value,label):
    if not isinstance(value,str) or not KEY.fullmatch(value):
        raise ValueError(f'{label}编号无效')
    return value


def quantity(value,label,low=0,high=100_000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{label}须使用 {low} 至 {high} 的整数')
    return value


def local_day(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value,re.ASCII):
        raise ValueError('查询日期须为 YYYY-MM-DD')
    return date.fromisoformat(value)


def normalized(value):
    if not isinstance(value,str) or len(value)>80:
        raise ValueError('季节词应为最多 80 字的文本')
    return unicodedata.normalize('NFKC',value).strip().casefold()


def matches_season(month, intervals):
    return any(start <= month <= end if start <= end else month >= start or month <= end for start,end in intervals)


def bill(rate, loads):
    charge = sum(value * unit for value,unit in zip(loads,rate['milli_cents'],strict=True))
    return rate['charge'] + (charge + 500) // 1000


def disqualified(rate, zone, meter, usage, day):
    if rate['zone'] != zone or meter not in rate['meter'] or usage not in rate['usage']:
        return '供电区、表型或用途不适用'
    closing = local_day(rate['withdraw_on']) if rate.get('withdraw_on') else local_day(rate['end'])
    if rate['status'] != 'open' or not local_day(rate['start']) <= day < min(local_day(rate['end']),closing):
        return '当前受理期已过或未到'
    if not matches_season(day.month, rate['months']):
        return '月份未落在计费季节'
    return None


def request_loads(value):
    if not isinstance(value,list) or len(value)!=3:
        raise ValueError('需提供峰平谷三档整数千瓦时')
    return tuple(quantity(item,'千瓦时',0,30000) for item in value)
