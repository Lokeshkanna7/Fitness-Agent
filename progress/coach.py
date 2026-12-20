"""Deterministic, read-only progress summaries for common coach requests."""
import re
from datetime import date,timedelta
from .service import LABELS

def compact(report):
    # Keep the model context bounded: no daily details or unbounded exercise catalog.
    def window(w):
        return {**{k:v for k,v in w.items() if k!='workout'},
                'workout':{k:v for k,v in w['workout'].items() if k not in ('exercises','muscle_groups')}}
    return {'current':window(report['current']),'previous':window(report['previous']),
            'weight_average_change_kg':report['weight_average_change_kg'],'notes':report['notes']}

def display(v,fmt='.1f'):
    return format(v,fmt) if v is not None else 'Not recorded / insufficient data'

def summary(report):
    w=report['current']; prev=report['previous']
    lines=[f"**Weekly progress: {w['start']} to {w['end']}**",
           f"Food logged on {w['food_logged_days']}/7 dates. Averages below use eligible logged dates, not all seven dates."]
    for n,label in LABELS.items():
        x=w['nutrition'][n]; y=prev['nutrition'][n]
        line=f"- {label}: {display(x['average_logged'])} average ({x['valid_days']}/7 dates); prior average {display(y['average_logged'])} ({y['valid_days']}/7 dates)."
        if x['paired_days']:
            line+=f" Matched-date logged average {x['paired_average_logged']:.1f}, saved target average {x['paired_average_target']:.1f} ({x['paired_days']} dates)."
        lines.append(line)
    lines.extend([f"- Weight: {display(w['weight']['average_kg'])} kg average ({w['weight']['observed_days']}/7 dates).",
                  f"- Average steps: {display(w['steps']['average'],',.0f')} ({w['steps']['observed_days']}/7 dates).",
                  f"- Workouts: {w['workout']['sessions']} sessions, {w['workout']['sets']} sets (previous window: {prev['workout']['sessions']} sessions).",
                  f"- Change in seven-day average weight: {display(report['weight_average_change_kg'],'+.2f')} kg.",
                  '**Review notes**', *['- '+x for x in report['notes']]])
    return '\n'.join(lines)

def route_week(text,tools):
    # Exact phrases only; dates or other requests are delegated to native tools.
    q=re.sub(r'[.!?]+$','',text.strip().casefold())
    if q in ('show charts for my weekly progress','show my weekly progress as charts','show my weekly progress charts','weekly progress charts','show weekly progress charts'):
        q='show my weekly progress'
    match=re.fullmatch(r'(?:please )?(?:show(?: me)? |give me |review |summarize |how was )?(?:my )?(weekly (?:progress|summary|report|analytics)|progress this week|progress last week|last week(?:’s|\x27s) progress|last 7 days(?: of progress)?)',q)
    if not match: return None
    end=date.fromisoformat(tools.today())
    if 'last week' in q:
        end-=timedelta(days=end.weekday()+1)
    elif 'this week' in q:
        # Explicit calendar week requests must not silently use a rolling window.
        return {'text':'Weekly progress uses a rolling seven-day window. Say “weekly progress” for the most recent seven days, or choose an exact ending date on Progress.','draft':None,'evidence':[]}
    report=tools.weekly_progress(end.isoformat())
    return {'text':summary(report),'draft':None,'evidence':[{'tool':'weekly_progress','result':report}]}
