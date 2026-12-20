from database.connection import begin_write
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from uuid import uuid4
import json
from sqlalchemy import MetaData, Table, inspect, select, insert, update, delete, func

NUTRIENTS = ('calories','protein_g','carbs_g','fat_g','fiber_g')
def uid(): return str(uuid4())
def now(): return datetime.now(timezone.utc).isoformat(timespec='microseconds')

class Repository:
    def __init__(self, engine):
        self.engine = engine
        self.meta = MetaData()
        if engine.dialect.name=='postgresql':
            # A generated rowid preserves deterministic tie-breaking without
            # changing the pre-existing API/domain record shape.
            inspector=inspect(engine)
            for name in inspector.get_table_names():
                columns=[x['name'] for x in inspector.get_columns(name) if x['name']!='rowid']
                Table(name,self.meta,autoload_with=engine,include_columns=columns,resolve_fks=False)
        else:
            self.meta.reflect(bind=engine)
    def table(self, name): return self.meta.tables[name]
    def add(self, table_name, **values):
        # Trusted service/fixture interface only; never expose to the LLM.
        values.setdefault('id', uid())
        with self.engine.begin() as c:
            c.execute(insert(self.table(table_name)).values(**values))
        return values['id']
    def user_rows(self, name, user_id):
        t = self.table(name)
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(t).where(t.c.user_id==user_id)).mappings()]
    def edit_weight(self, user_id, entry_id, weight_kg):
        if not 0 < weight_kg < float('inf'): raise ValueError('Invalid weight')
        t=self.table('weight_entries')
        with self.engine.begin() as c:
            return c.execute(update(t).where(t.c.id==entry_id,t.c.user_id==user_id).values(weight_kg=weight_kg)).rowcount
    def delete_weight(self,user_id,entry_id):
        t=self.table('weight_entries')
        with self.engine.begin() as c:
            return c.execute(delete(t).where(t.c.id==entry_id,t.c.user_id==user_id)).rowcount
    def preview_meal(self,user_id,day,meal_type,items,session_id=None,replace_id=None):
        date.fromisoformat(day)
        if not items or meal_type not in ('breakfast','lunch','dinner','snack','other'): raise ValueError('Invalid meal')
        from math import isfinite
        snapshots=[]
        t=self.table('food_catalog')
        with self.engine.connect() as c:
            for food_id, grams in items:
                if not isfinite(grams) or grams<=0: raise ValueError('Invalid grams')
                f=c.execute(select(t).where(t.c.id==food_id)).mappings().one()
                snapshots.append(dict(food_id=food_id,name=f['name'],source=f['source'],preparation=f['preparation'],quantity_g=grams,**{n:None if f[n] is None else f[n]*grams/f['basis_g'] for n in NUTRIENTS}))
        payload=dict(day=day,meal_type=meal_type,items=snapshots)
        from agent.memory import create_pending
        action=create_pending(self,user_id,'meal',payload,session_id,replace_id)
        return action,payload
    def confirm_meal(self,user_id,action_id):
        a=self.table('pending_actions'); m=self.table('meals'); f=self.table('food_entries'); u=self.table('users')
        with self.engine.begin() as c:
            begin_write(c)
            row=c.execute(select(a).where(a.c.id==action_id,a.c.user_id==user_id)).mappings().one()
            if row['kind']!='meal': raise ValueError('Action unavailable')
            if row['status']=='confirmed': return row['result_id']
            if row['status']!='pending' or row['kind']!='meal' or row['expires_at']<=now(): raise ValueError('Action unavailable')
            payload=json.loads(row['payload']); meal_id=uid()
            tz=c.execute(select(u.c.timezone).where(u.c.id==user_id)).scalar_one(); ZoneInfo(tz)
            c.execute(insert(m).values(id=meal_id,user_id=user_id,local_date=payload['day'],timezone=tz,logged_at=now(),meal_type=payload['meal_type'],action_id=action_id))
            c.execute(insert(f),[dict(id=uid(),meal_id=meal_id,**item) for item in payload['items']])
            c.execute(update(a).where(a.c.id==action_id).values(status='confirmed',result_id=meal_id))
            return meal_id
    def daily_totals(self,user_id,day):
        m=self.table('meals'); f=self.table('food_entries')
        with self.engine.connect() as c:
            rows=c.execute(select(f).join(m,f.c.meal_id==m.c.id).where(m.c.user_id==user_id,m.c.local_date==day)).mappings().all()
        return {'entry_count':len(rows),**{n:{'known_total':sum(r[n] for r in rows if r[n] is not None),'missing_count':sum(r[n] is None for r in rows)} for n in NUTRIENTS}}
