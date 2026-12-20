"""Read-only seven-day analytics over committed, dated SQLite records."""
from database.connection import begin_snapshot
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean
from zoneinfo import ZoneInfo
from sqlalchemy import select, literal_column
from database.repositories import NUTRIENTS
from fitness.service import CATALOG, day_value

LABELS=dict(calories='Calories (kcal)',protein_g='Protein (g)',carbs_g='Carbohydrates (g)',fat_g='Fat (g)',fiber_g='Fiber (g)')

def avg(values):
    return mean(values) if values else None

class ProgressService:
    def __init__(self,repo,user):
        self.r,self.user=repo,user
    def report(self,end_day):
        end=date.fromisoformat(day_value(end_day))
        start=end-timedelta(days=13)
        lo,hi=start.isoformat(),end.isoformat()
        t=self.r.table
        with self.r.engine.connect() as c:
            begin_snapshot(c)
            u=t('users')
            tz=c.execute(select(u.c.timezone).where(u.c.id==self.user)).scalar_one_or_none()
            if tz is None: raise ValueError('Unknown user')
            if end>datetime.now(ZoneInfo(tz)).date(): raise ValueError('End date cannot be in the future')
            def dated(q,table):
                return [dict(x) for x in c.execute(q.where(table.c.user_id==self.user,table.c.local_date.between(lo,hi))).mappings()]
            m,f=t('meals'),t('food_entries')
            foods=dated(select(f,m.c.local_date).join(m,f.c.meal_id==m.c.id),m)
            w=t('weight_entries')
            weights=dated(select(w).order_by(w.c.measured_at.desc(),literal_column('rowid').desc()),w)
            s,ws,e=t('workout_sessions'),t('workout_sets'),t('exercises')
            sessions=dated(select(s),s)
            sets=dated(select(ws,s.c.local_date,e.c.name).join(s,ws.c.session_id==s.c.id).join(e,ws.c.exercise_id==e.c.id),s)
            a=t('activity_entries'); activities=dated(select(a).order_by(a.c.recorded_at.desc(),literal_column('rowid').desc()),a)
            nt=t('nutrition_targets')
            targets=[dict(x) for x in c.execute(select(nt).where(nt.c.user_id==self.user,nt.c.effective_date<=hi).order_by(nt.c.effective_date)).mappings()]
        def group(rows):
            d=defaultdict(list)
            for row in rows: d[row['local_date']].append(row)
            return d
        foods,weights,sessions,sets,activities=map(group,(foods,weights,sessions,sets,activities))
        daily=[]; target=None; ti=0
        for i in range(14):
            day=(start+timedelta(days=i)).isoformat()
            while ti<len(targets) and targets[ti]['effective_date']<=day:
                target=targets[ti]; ti+=1
            entries=foods[day]
            nutrition={}
            for n in NUTRIENTS:
                known=[x[n] for x in entries if x[n] is not None]
                missing=len(entries)-len(known)
                nutrition[n]={'known_total':sum(known) if known else None,'missing_entries':missing,
                              'value':sum(known) if entries and not missing else None,
                              'target':target[n] if target else None}
            latest=next(iter(weights[day]),None)
            steps=next((x for x in activities[day] if x['activity_type']=='daily_steps' and x['steps'] is not None),None)
            durations=[x['duration_min'] for x in activities[day] if x['activity_type']!='daily_steps' and x['duration_min'] is not None]
            daily.append(dict(day=day,food_entries=len(entries),nutrition=nutrition,
                              weight_kg=latest['weight_kg'] if latest else None,
                              steps=steps['steps'] if steps else None,
                              activity_minutes=sum(durations) if durations else None,
                              workout_sessions=len(sessions[day]),workout_sets=len(sets[day])))
        def summarize(rows):
            days=[x['day'] for x in rows]
            nutrition={}
            for n in NUTRIENTS:
                vals=[x['nutrition'][n] for x in rows]
                complete=[x for x in vals if x['value'] is not None]
                paired=[x for x in complete if x['target'] is not None]
                nutrition[n]=dict(average_logged=avg([x['value'] for x in complete]),
                                  valid_days=len(complete),missing_value_days=sum(x['missing_entries']>0 for x in vals),
                                  paired_days=len(paired),
                                  paired_average_logged=avg([x['value'] for x in paired]),
                                  paired_average_target=avg([x['target'] for x in paired]),
                                  average_logged_minus_target=avg([x['value']-x['target'] for x in paired]))
            observed_weight=[x['weight_kg'] for x in rows if x['weight_kg'] is not None]
            observed_steps=[x['steps'] for x in rows if x['steps'] is not None]
            workout_sets=[x for d in days for x in sets[d]]
            groups=defaultdict(list); exercises=defaultdict(list)
            for x in workout_sets:
                groups[CATALOG.get(x['name'],'Unclassified')].append(x)
                exercises[x['name']].append(x)
            def exercise_stats(items):
                known=[x for x in items if x['load_kg'] is not None]
                return dict(sets=len(items),reps=sum(x['reps'] for x in items),
                            days=len({x['local_date'] for x in items}),
                            max_known_load_kg=max((x['load_kg'] for x in known),default=None),
                            known_load_volume_kg=sum(x['load_kg']*x['reps'] for x in known) if known else None,
                            sets_missing_load=len(items)-len(known))
            mins=[x['activity_minutes'] for x in rows if x['activity_minutes'] is not None]
            return dict(start=days[0],end=days[-1],food_logged_days=sum(x['food_entries']>0 for x in rows),
                        nutrition=nutrition,weight=dict(average_kg=avg(observed_weight),observed_days=len(observed_weight)),
                        steps=dict(average=avg(observed_steps),observed_days=len(observed_steps),
                                   logged_total=sum(observed_steps) if observed_steps else None),
                        activity_minutes=dict(logged_total=sum(mins) if mins else None,observed_days=len(mins)),
                        workout=dict(sessions=sum(x['workout_sessions'] for x in rows),
                                     days=sum(x['workout_sessions']>0 for x in rows),sets=len(workout_sets),
                                     muscle_groups={k:len(v) for k,v in sorted(groups.items())},
                                     exercises={k:exercise_stats(v) for k,v in sorted(exercises.items())}))
        previous,current=summarize(daily[:7]),summarize(daily[7:])
        # Minimum coverage is an engineering rule for reporting, not clinical significance.
        weight_delta=None
        if min(previous['weight']['observed_days'],current['weight']['observed_days'])>=3:
            weight_delta=current['weight']['average_kg']-previous['weight']['average_kg']
        notes=[]
        if end==datetime.now(ZoneInfo(tz)).date():
            notes.append("The ending date includes today, which may still be in progress.")
        if current['food_logged_days']<7:
            notes.append('Some dates have no food records. Unlogged days are unknown, not zero intake.')
        if any(x['missing_value_days'] for x in current['nutrition'].values()):
            notes.append('Some logged foods lack nutrient values. Affected dates are excluded from that nutrient’s average.')
        notes.append('Reported food averages reflect recorded items only; a logged date may still be incomplete. Target differences are not measured energy deficits.')
        if weight_delta is None:
            notes.append('Not enough weight observations for a weekly comparison (at least 3 distinct dates in each window).')
        else:
            notes.append('Weekly weight comparison is descriptive; short-term changes do not establish changes in body fat or muscle.')
        if current['steps']['observed_days']<7:
            notes.append('Steps are missing for some dates; averages use only recorded daily totals.')
        if not current['workout']['sessions']:
            notes.append('No workout sessions recorded in this window; this does not prove inactivity.')
        notes.append('Keep your logs consistent, review saved data for omissions, and use comparable exercise technique and load units. No automatic calorie, weight or training targets are changed.')
        return dict(current=current,previous=previous,weight_average_change_kg=weight_delta,
                    daily=daily[7:],notes=notes)
