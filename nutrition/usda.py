import json
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from urllib.error import URLError
from math import isfinite

def parse_food(food):
    # FDC search response nutrient amounts are per 100 g; accept only expected units.
    if not isinstance(food,dict) or not isinstance(food.get('description'),str) or not food['description'].strip() or not food.get('fdcId'): return None
    nutrients={}
    for n in food.get('foodNutrients') or []:
        if not isinstance(n,dict): continue
        num=str(n.get('nutrientNumber','')); val=n.get('value'); unit=str(n.get('unitName','')).upper()
        if not isinstance(val,bool) and isinstance(val,(int,float)) and isfinite(val) and val>=0:
            nutrients[(num,unit)]=val
    calories=nutrients.get(('208','KCAL'))
    if calories is None: return None
    return dict(name=food['description'],source='USDA',source_key=str(food['fdcId']),basis_g=100.,calories=calories,protein_g=nutrients.get(('203','G')),carbs_g=nutrients.get(('205','G')),fat_g=nutrients.get(('204','G')),fiber_g=nutrients.get(('291','G')))

def search(query,key):
    if not query.strip() or not key.strip(): raise ValueError('Food query and USDA API key required')
    url='https://api.nal.usda.gov/fdc/v1/foods/search?'+urlencode({'api_key':key})
    req=Request(url,data=json.dumps({'query':query,'pageSize':20,'dataType':['Foundation','SR Legacy','Survey (FNDDS)']}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=15) as response: payload=json.load(response)
    except (URLError,TimeoutError,ValueError): raise RuntimeError('USDA lookup failed; check key, connection or quota. Local foods remain available.') from None
    if not isinstance(payload,dict) or not isinstance(payload.get('foods'),list): raise RuntimeError('USDA returned an unexpected response. Please retry.')
    return [v for f in payload['foods'] if (v:=parse_food(f)) is not None]
