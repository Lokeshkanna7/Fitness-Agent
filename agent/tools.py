from database.connection import begin_write
from datetime import datetime,date,timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select,insert,update
from database.repositories import uid,now,NUTRIENTS
from nutrition.service import NutritionService
from fitness.service import FitnessService,number,integer,day_value
from calculations.profile_service import ProfileService
import json
from .reliability import food_matches

S={'type':'string'}; N={'type':'number'}; I={'type':'integer'}
def arr(props): return {'type':'array','items':{'type':'object','properties':props,'required':list(props),'additionalProperties':False}}
def spec(name,desc,props): return {'type':'function','function':{'name':name,'description':desc,'parameters':{'type':'object','properties':props,'required':list(props),'additionalProperties':False}}}
SCHEMAS=[spec('weekly_progress','Read-only seven-day progress and preceding seven days, ending on an explicit local date. Estimates based only on logs; never change targets.',{'end_day':S}),spec('profile','Get saved profile and targets',{}),spec('nutrition','Get daily nutrient totals and targets',{'day':S}),spec('foods','Search cached foods by name; use exact returned ID for previews',{'query':S}),spec('exercises','Search exercise catalog by name',{'query':S}),spec('plans','List saved workout plans and exercises',{}),spec('weight_history','Get recent weight trends',{}),spec('progression','Get recent exercise performance using exact exercise ID',{'exercise_id':S}),spec('activity','Get recorded activities on a date',{'day':S}),spec('preview_meal','Prepare meal draft, never save; quantities in grams',{'day':S,'meal_type':S,'items':arr({'food_id':S,'grams':N})}),spec('preview_workout','Prepare workout draft; explicit kg (null for unknown); one item per completed set',{'day':S,'items':arr({'exercise_id':S,'reps':I,'load_kg':{'type':['number','null']}})}),spec('preview_weight','Prepare weight draft in kg',{'day':S,'kg':N}),spec('preview_steps','Prepare total daily steps draft',{'day':S,'steps':I})]

class Tools:
    def __init__(self,repo,user,session_id=None):
        self.r,self.user,self.session_id=repo,user,session_id; self.n=NutritionService(repo); self.f=FitnessService(repo)
        self.f.seed_catalog()
        t=repo.table('users')
        with repo.engine.connect() as c: self.tz=c.execute(select(t.c.timezone).where(t.c.id==user)).scalar_one()
    def today(self): return datetime.now(ZoneInfo(self.tz)).date().isoformat()
    def call(self,name,args):
        allowed={s['function']['name']:s['function']['parameters']['required'] for s in SCHEMAS}
        if name not in allowed or not isinstance(args,dict) or set(args)!=set(allowed[name]): raise ValueError('Unsupported tool or arguments')
        return getattr(self,name)(**args)
    def weekly_progress(self,end_day):
        from progress.service import ProgressService
        from progress.coach import compact
        return compact(ProgressService(self.r,self.user).report(self._day(end_day)))
    def profile(self):
        p=ProfileService(self.r).load()
        if not p or p['user_id']!=self.user: raise ValueError('Profile unavailable')
        return p
    def nutrition(self,day): return self.n.summary(self.user,day_value(day))
    def foods(self,query):
        if not isinstance(query,str) or not query.strip(): raise ValueError('Enter food search text')
        return food_matches(self.n.catalog(),query)[:15]
    def exercises(self,query):
        if not isinstance(query,str): raise ValueError('Invalid search')
        return [x for x in self.f.exercises() if query.casefold() in x['name'].casefold()][:30]
    def plans(self): return [dict(name=p['name'],items=self.f.plan_items(self.user,p['id'])) for p in self.f.plans(self.user)[:20]]
    def weight_history(self): return self.f.weight_trend(self.user)[-30:]
    def progression(self,exercise_id): return self.f.progression(self.user,exercise_id)[-20:]
    def activity(self,day): return [x for x in self.f.activities(self.user) if x['local_date']==day_value(day)][:30]
    def _day(self,day):
        day_value(day)
        if day>self.today(): raise ValueError('Cannot log future consumption or completed activity')
        return day
    def _draft(self,kind,payload):
        from .memory import create_pending
        aid=create_pending(self.r,self.user,kind,payload,self.session_id)
        return {'draft':{'id':aid,'kind':kind,'payload':payload}}
    def preview_meal(self,day,meal_type,items,replace_id=None):
        self._day(day)
        if not isinstance(items,list) or not 1<=len(items)<=30: raise ValueError('Provide 1–30 foods')
        for x in items:
            if set(x)!= {'food_id','grams'}: raise ValueError('Invalid food item')
            number(x['grams'],0.01,10000,'grams')
        action,payload=self.r.preview_meal(self.user,day,meal_type,[(x['food_id'],x['grams']) for x in items],self.session_id,replace_id)
        return {'draft':{'id':action,'kind':'meal','payload':payload}}
    def preview_workout(self,day,items,duration_min=None):
        self._day(day)
        if not isinstance(items,list) or not 1<=len(items)<=100: raise ValueError('Provide 1–100 completed sets')
        names={x['id']:x['name'] for x in self.f.exercises()}; rows=[]
        for x in items:
            if set(x)!= {'exercise_id','reps','load_kg'} or x['exercise_id'] not in names: raise ValueError('Invalid exercise set')
            rows.append(dict(exercise_id=x['exercise_id'],name=names[x['exercise_id']],reps=integer(x['reps'],1,1000,'reps'),load_kg=None if x['load_kg'] is None else number(x['load_kg'],0,2000,'load')))
        payload=dict(day=day,items=rows)
        if duration_min is not None: payload['duration_min']=number(duration_min,0,1440,'duration')
        return self._draft('workout',payload)
    def preview_weight(self,day,kg,notes=''):
        if not isinstance(notes,str) or len(notes)>500: raise ValueError('Invalid notes')
        payload=dict(day=self._day(day),kg=number(kg,30,300,'weight'))
        if notes: payload['notes']=notes
        return self._draft('weight',payload)
    def preview_steps(self,day,steps): return self._draft('steps',dict(day=self._day(day),steps=integer(steps,0,100000,'steps')))
    def confirm(self,draft):
        # UI-only entrypoint. Non-meal writes and idempotency marker share one transaction.
        kind,p,aid=draft['kind'],draft['payload'],draft['id']
        if kind=='meal':
            return self.r.confirm_meal(self.user,aid)
        stamp=now(); a=self.r.table('pending_actions')
        with self.r.engine.begin() as c:
            begin_write(c)
            old=c.execute(select(a).where(a.c.id==aid,a.c.user_id==self.user)).mappings().first()
            if not old or old['kind']!=kind: raise ValueError('Action unavailable')
            if old['status']=='confirmed': return old['result_id']
            if old['status']!='pending' or old['expires_at']<=stamp: raise ValueError('Action unavailable')
            p=json.loads(old['payload'])
            self._day(p['day'])
            def add(table,**kw):
                key=uid(); c.execute(insert(self.r.table(table)).values(id=key,**kw)); return key
            common=dict(user_id=self.user,local_date=p['day'],timezone=self.tz)
            if kind=='weight': result=add('weight_entries',**common,measured_at=stamp,weight_kg=number(p['kg'],30,300,'weight'),notes=p.get('notes') or 'Confirmed draft')
            elif kind=='steps':
                from sqlalchemy import delete
                t=self.r.table('activity_entries'); c.execute(delete(t).where(t.c.user_id==self.user,t.c.local_date==p['day'],t.c.activity_type=='daily_steps',t.c.source=='manual'))
                result=add('activity_entries',**common,recorded_at=stamp,activity_type='daily_steps',steps=integer(p['steps'],0,100000,'steps'),source='manual')
            elif kind=='workout':
                result=add('workout_sessions',**common,started_at=stamp,duration_min=p.get('duration_min')); counts={}
                for x in p['items']:
                    ex=x['exercise_id']; counts[ex]=counts.get(ex,0)+1
                    add('workout_sets',session_id=result,exercise_id=ex,set_number=counts[ex],reps=integer(x['reps'],1,1000,'reps'),load_kg=None if x['load_kg'] is None else number(x['load_kg'],0,2000,'load'))
            else: raise ValueError('Unsupported action')
            c.execute(update(a).where(a.c.id==aid).values(status='confirmed',result_id=result))
            return result
    def cancel(self,draft):
        a=self.r.table('pending_actions')
        with self.r.engine.begin() as c:
            return c.execute(update(a).where(a.c.id==draft['id'],a.c.user_id==self.user,a.c.kind==draft['kind'],a.c.status=='pending').values(status='cancelled')).rowcount
