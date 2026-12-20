from database.connection import begin_write
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select, insert, update, literal_column
from database.repositories import uid, now
from .engine import estimate
import json

class ProfileService:
    def __init__(self,repo): self.repo=repo
    def load(self):
        r=self.repo
        with r.engine.connect() as c:
            users=c.execute(select(r.table('users'))).mappings().all()
            if len(users)>1: raise ValueError('Prototype supports only one user')
            if not users: return None
            u=users[0]; result={'user_id':u['id']}
            for table,key,order in [('profiles','profile','effective_at'),('goals','goal','start_date'),('weight_entries','weight','measured_at'),('nutrition_targets','target','effective_date')]:
                t=r.table(table); row=c.execute(select(t).where(t.c.user_id==u['id']).order_by(t.c[order].desc(),literal_column('rowid').desc()).limit(1)).mappings().first(); result[key]=dict(row) if row else None
            return result
    def save(self,age,weight_kg,height_cm,equation_sex,activity_factor,goal,preferences=''):
        values=estimate(age,weight_kg,height_cm,equation_sex,activity_factor,goal)
        r=self.repo
        with r.engine.begin() as c:
            begin_write(c)
            stamp=now()
            users=c.execute(select(r.table('users'))).mappings().all()
            if len(users)>1: raise ValueError('Prototype supports only one user')
            if users: user=users[0]['id']; tz=users[0]['timezone']
            else:
                user=uid(); tz='America/Chicago'; c.execute(insert(r.table('users')).values(id=user,timezone=tz,created_at=stamp))
            # The clock may repeat a timestamp (especially on Windows) or
            # move backwards. Allocate a strictly increasing profile timestamp
            # inside the same write transaction, preserving the unique constraint.
            profiles=r.table('profiles')
            previous=c.execute(select(profiles.c.effective_at).where(profiles.c.user_id==user).order_by(profiles.c.effective_at.desc()).limit(1)).scalar_one_or_none()
            if previous is not None:
                last=datetime.fromisoformat(previous)
                current=datetime.fromisoformat(stamp)
                if current <= last:
                    stamp=(last+timedelta(microseconds=1)).isoformat(timespec='microseconds')
            day=datetime.now(ZoneInfo(tz)).date().isoformat()
            def add(name,**kw): c.execute(insert(r.table(name)).values(id=uid(),user_id=user,**kw))
            add('profiles',effective_at=stamp,age=age,height_cm=height_cm,equation_sex=equation_sex,activity_factor=activity_factor,preferences=json.dumps({'diet':preferences}))
            g=r.table('goals'); old=c.execute(select(g).where(g.c.user_id==user,g.c.start_date==day)).mappings().all()
            if old: c.execute(update(g).where(g.c.user_id==user,g.c.start_date==day).values(goal_type=goal))
            else: add('goals',start_date=day,goal_type=goal)
            add('weight_entries',local_date=day,timezone=tz,measured_at=stamp,weight_kg=weight_kg,notes='Profile measurement')
            t=r.table('nutrition_targets'); target={k:values[k] for k in ('calories','protein_g','carbs_g','fat_g','fiber_g')}; target['method']='mifflin_v1_fixed_goal_offset'
            match=(t.c.user_id==user)&(t.c.effective_date==day)
            if c.execute(select(t.c.id).where(match)).first(): c.execute(update(t).where(match).values(**target))
            else: add('nutrition_targets',effective_date=day,**target)
        return values
