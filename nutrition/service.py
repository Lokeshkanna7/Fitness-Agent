from database.connection import begin_write
from datetime import date
from math import isfinite
from sqlalchemy import select, insert, update, delete
from database.repositories import NUTRIENTS, uid

class NutritionService:
    def __init__(self, repo): self.repo=repo
    def catalog(self, query=''):
        t=self.repo.table('food_catalog')
        with self.repo.engine.connect() as c:
            rows=c.execute(select(t).order_by(t.c.name)).mappings().all()
        return [dict(r) for r in rows if query.casefold() in r['name'].casefold()]
    def cache(self, name, preparation, basis_g, calories, protein_g=None, carbs_g=None, fat_g=None, fiber_g=None, source='manual', source_key=None):
        if not name.strip() or preparation not in ('raw','cooked','as_sold','unknown'): raise ValueError('Name and preparation required')
        if not isfinite(basis_g) or basis_g<=0 or calories is None: raise ValueError('Invalid serving basis or calories')
        values=dict(name=name.strip(),preparation=preparation,basis_g=basis_g,calories=calories,protein_g=protein_g,carbs_g=carbs_g,fat_g=fat_g,fiber_g=fiber_g,source=source,source_key=source_key)
        for n in NUTRIENTS:
            if values[n] is not None and (not isfinite(values[n]) or values[n]<0): raise ValueError('Invalid nutrient value')
        t=self.repo.table('food_catalog')
        with self.repo.engine.begin() as c:
            begin_write(c)
            old=c.execute(select(t.c.id).where(t.c.source==source,t.c.source_key==source_key)).scalar_one_or_none() if source_key is not None else None
            if old: c.execute(update(t).where(t.c.id==old).values(**values)); return old
            key=uid(); c.execute(insert(t).values(id=key,**values)); return key
    def history(self,user,day):
        date.fromisoformat(day); m=self.repo.table('meals'); f=self.repo.table('food_entries')
        with self.repo.engine.connect() as c:
            meals=c.execute(select(m).where(m.c.user_id==user,m.c.local_date==day).order_by(m.c.logged_at)).mappings().all()
            return [dict(row,items=[dict(x) for x in c.execute(select(f).where(f.c.meal_id==row['id'])).mappings()]) for row in meals]
    def summary(self,user,day):
        date.fromisoformat(day); totals=self.repo.daily_totals(user,day); t=self.repo.table('nutrition_targets')
        with self.repo.engine.connect() as c:
            target=c.execute(select(t).where(t.c.user_id==user,t.c.effective_date<=day).order_by(t.c.effective_date.desc()).limit(1)).mappings().first()
        return {n:dict(totals[n],target=target[n] if target else None,remaining=target[n]-totals[n]['known_total'] if target and target[n] is not None and not totals[n]['missing_count'] else None) for n in NUTRIENTS}
    def repeat(self,user,meal_id,day):
        # Copy historical nutrient snapshots, not current catalog values.
        from database.repositories import now
        from datetime import datetime,timezone,timedelta
        import json
        date.fromisoformat(day); m=self.repo.table('meals'); f=self.repo.table('food_entries')
        with self.repo.engine.connect() as c:
            old=c.execute(select(m).where(m.c.id==meal_id,m.c.user_id==user)).mappings().first()
            if not old: raise ValueError('Meal not found')
            items=[{k:v for k,v in x.items() if k not in ('id','meal_id')} for x in c.execute(select(f).where(f.c.meal_id==meal_id)).mappings()]
        if not items: raise ValueError('Empty meal')
        payload=dict(day=day,meal_type=old['meal_type'],items=items); stamp=datetime.now(timezone.utc)
        action=self.repo.add('pending_actions',user_id=user,kind='meal',payload=json.dumps(payload,allow_nan=False),created_at=stamp.isoformat(timespec='microseconds'),expires_at=(stamp+timedelta(minutes=30)).isoformat(timespec='microseconds'))
        return action,payload
    def edit_quantity(self,user,entry_id,grams):
        if not isfinite(grams) or grams<=0: raise ValueError('Invalid grams')
        f=self.repo.table('food_entries'); m=self.repo.table('meals')
        with self.repo.engine.begin() as c:
            begin_write(c)
            row=c.execute(select(f).join(m,f.c.meal_id==m.c.id).where(f.c.id==entry_id,m.c.user_id==user)).mappings().first()
            if not row: raise ValueError('Entry not found')
            c.execute(update(f).where(f.c.id==entry_id).values(quantity_g=grams,**{n:None if row[n] is None else row[n]*grams/row['quantity_g'] for n in NUTRIENTS}))
    def delete_meal(self,user,meal_id):
        m=self.repo.table('meals')
        with self.repo.engine.begin() as c: return c.execute(delete(m).where(m.c.id==meal_id,m.c.user_id==user)).rowcount
