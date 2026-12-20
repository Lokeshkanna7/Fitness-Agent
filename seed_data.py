from database.connection import engine_for
from database.repositories import Repository, now
from pathlib import Path

def seed(path):
    r=Repository(engine_for(path))
    user=r.add('users',created_at=now(),timezone='America/Chicago')
    r.add('profiles',user_id=user,effective_at=now(),age=30,height_cm=170,equation_sex='male',activity_factor=1.5)
    food=r.add('food_catalog',name='Synthetic cooked rice',source='fixture',preparation='cooked',basis_g=100,calories=130,protein_g=2.7,carbs_g=28,fat_g=.3)
    action,_=r.preview_meal(user,'2026-01-01','lunch',[(food,200)])
    r.confirm_meal(user,action)
    r.add('weight_entries',user_id=user,local_date='2026-01-01',timezone='America/Chicago',measured_at=now(),weight_kg=70)
    return r,user,food
if __name__=='__main__':
    path=Path('data/demo.db')
    if path.exists(): raise SystemExit('Demo already exists; use a new database or remove demo.db manually.')
    r,u,_=seed(path)
    print(r.daily_totals(u,'2026-01-01'))
