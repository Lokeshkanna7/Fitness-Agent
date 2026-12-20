"""Catalog-first meal resolution; USDA data is reviewed before any meal is saved."""
import re
from math import isfinite
from .reliability import food_matches
from .tools import spec,arr,S,N
from nutrition import usda
from fitness.service import number
from database.repositories import uid,NUTRIENTS

RESOLVE_SCHEMA=spec('resolve_meal','For an explicit meal log request, resolve every food by name, preparation and grams, searching USDA if not cached. User selects matches, then confirms meal. Ask for missing information first.',{'day':S,'meal_type':S,'items':arr({'query':S,'preparation':{'type':'string','enum':['raw','cooked','as_sold']},'grams':N})})
PLACEHOLDER=re.compile(r'^(?:a |some |the )?(?:food|something|item|meal)(?:\b.*)?$',re.I)
PREPS={'raw','cooked','as_sold'}

def result(text,draft=None,selection=None,evidence=None):
    return {'text':text,'draft':draft,'selection':selection,'evidence':evidence or []}

def requested_preparation(query):
    words=set(re.findall(r'[a-z]+',query.casefold()))
    preps=words & {'raw','cooked'}
    if {'as','sold'}<=words: preps.add('as_sold')
    return next(iter(preps)) if len(preps)==1 else None

def conflict(name,prep):
    words=set(re.findall(r'[a-z]+',name.casefold()))
    # Only reject explicit contradictions. User reviews all other results.
    return (prep=='raw' and bool(words & {'cooked','boiled','fried','roasted','baked','grilled','steamed'})) or (prep=='cooked' and bool(words & {'raw','uncooked'}))

class FoodResolver:
    def __init__(self,tools,key='',lookup=None):
        self.tools=tools; self.key=key.strip(); self.lookup=lookup or usda.search

    def resolve(self,day,meal_type,items):
        self.tools._day(day)
        if meal_type not in ('breakfast','lunch','dinner','snack','other') or not isinstance(items,list) or not 1<=len(items)<=8:
            raise ValueError('Use a valid meal type and 1–8 foods.')
        validated=[]
        for item in items:
            if not isinstance(item,dict) or set(item)!={'query','preparation','grams'}: raise ValueError('Missing food details')
            q=item['query']
            if not isinstance(q,str) or not q.strip() or len(q)>160 or PLACEHOLDER.fullmatch(q.strip()):
                return result('Which specific food did you eat? Please include its name, preparation and quantity.')
            prep=item['preparation']
            if prep not in PREPS or conflict(q,prep): return result(f'Please clarify the preparation of {q} (raw, cooked or as sold).')
            grams=number(item['grams'],0.01,10000,'grams')
            validated.append((q.strip(),prep,grams))
        groups=[]; evidence=[]; local=self.tools.n.catalog(); searches={}
        for q,prep,grams in validated:
            label=prep.replace('_',' ')
            search_q=q if requested_preparation(q)==prep else f'{q} {label}'
            matches=[x for x in food_matches(local,search_q) if x['preparation']==prep]
            exact=[x for x in matches if x['name'].casefold()==q.casefold()]
            if exact: matches=exact
            if matches:
                choices=[dict(kind='local',food=x) for x in matches[:15]]
            else:
                if not self.key:
                    return result('No matching cached food was found. Enter your USDA API key in AI Coach and repeat your request (or use Nutrition to add it).')
                try:
                    if search_q not in searches: searches[search_q]=self.lookup(search_q,self.key)
                    candidates=searches[search_q]
                except (RuntimeError,ValueError,TimeoutError,OSError):
                    return result('USDA lookup failed. Check your API key, internet connection or rate limit. No meal was saved.')
                choices=[]; seen=set()
                for x in candidates:
                    if not isinstance(x,dict) or x.get('source')!='USDA' or not x.get('source_key') or not isinstance(x.get('name'),str) or conflict(x['name'],prep): continue
                    if x['source_key'] in seen: continue
                    seen.add(x['source_key'])
                    # A prior manual classification of the same FDC ID must not be silently changed.
                    existing=next((r for r in local if r['source']=='USDA' and r['source_key']==x['source_key']),None)
                    if existing:
                        if existing['preparation']==prep: choices.append(dict(kind='local',food=existing))
                    else: choices.append(dict(kind='usda',food=x))
                choices=choices[:15]
                if not choices:
                    return result(f'No suitable USDA match was found for {q}. Try a more specific food name or add it manually in Nutrition. No meal was saved.')
            groups.append(dict(query=q,preparation=prep,grams=grams,choices=choices))
        if all(len(g['choices'])==1 and g['choices'][0]['kind']=='local' for g in groups):
            draft=self.tools.preview_meal(day,meal_type,[{'food_id':g['choices'][0]['food']['id'],'grams':g['grams']} for g in groups])['draft']
            return result('Review your meal below. Nothing has been logged yet.',draft=draft)
        # Keep only server-returned candidates, not model-generated IDs/nutrients.
        selection=dict(day=day,meal_type=meal_type,groups=groups)
        if self.tools.session_id is not None:
            from .memory import create_pending
            aid=create_pending(self.tools.r,self.tools.user,'selection',selection,self.tools.session_id)
        else: aid=uid()
        return result('Select the correct food for each item. USDA foods will be cached after you approve the selection. No meal has been logged.',selection=dict(id=aid,**selection))

    def select(self,selection,indices):
        if self.tools.session_id is not None:
            from .memory import Memory
            pending=Memory(self.tools.r,self.tools.user).pending(self.tools.session_id)
            if not pending or pending['kind']!='selection' or pending['id']!=selection['id']:
                raise ValueError('Food selection no longer available')
            selection=dict(id=pending['id'],**pending['payload'])
        groups=selection['groups']
        if len(indices)!=len(groups): raise ValueError('Select each food')
        chosen=[]
        local=self.tools.n.catalog()
        for g,i in zip(groups,indices):
            if type(i) is not int or not 0<=i<len(g['choices']): raise ValueError('Invalid selection')
            c=g['choices'][i]; food=c['food']; prep=g['preparation']
            if c['kind']=='local':
                fresh=next((x for x in local if x['id']==food['id'] and x['preparation']==prep),None)
                if fresh is None: raise ValueError('Local food changed; retry meal')
                chosen.append((fresh['id'],None,g['grams'],prep))
            elif c['kind']=='usda':
                if food['source']!='USDA' or conflict(food['name'],prep): raise ValueError('Invalid USDA selection')
                old=next((x for x in local if x['source']=='USDA' and x['source_key']==food['source_key']),None)
                if old and old['preparation']!=prep: raise ValueError('Cached food has a different preparation')
                chosen.append((old['id'] if old else None,food,g['grams'],prep))
            else: raise ValueError('Invalid food source')
        # Check collisions within a multi-food request before any cache write.
        prep_by_id={}
        for fid,f,grams,prep in chosen:
            if f:
                key=f['source_key']
                if key in prep_by_id and prep_by_id[key]!=prep: raise ValueError('Same USDA record selected with conflicting preparation')
                prep_by_id[key]=prep
        items=[]
        for fid,f,grams,prep in chosen:
            if fid is None:
                fid=self.tools.n.cache(**f,preparation=prep)
            items.append({'food_id':fid,'grams':grams})
        return self.tools.preview_meal(selection['day'],selection['meal_type'],items,replace_id=selection['id'] if self.tools.session_id is not None else None)['draft']
