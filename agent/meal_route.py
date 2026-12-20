"""Narrow deterministic route for explicit single-food gram-based log requests.

Complex requests fall through to the validated LLM loop, never auto-confirm.
"""
import re
from datetime import date,timedelta
from .reliability import food_matches

MEAL = re.compile(
    r"^(?:please\s+)?log\s+(?P<grams>\d+(?:\.\d+)?)\s*(?:g|grams?)\s+(?:of\s+)?"
    r"(?P<food>[a-z][a-z ,\-]*?)\s+for\s+(?P<meal>breakfast|lunch|dinner|snack)"
    r"\s+(?P<day>today|yesterday|\d{4}-\d{2}-\d{2})[.!]?$", re.I)

def route_meal(text,tools,resolver=None):
    m=MEAL.fullmatch(text.strip())
    if not m:
        if resolver is not None and re.fullmatch(r'(?:please\s+)?log\s+(?:some|a portion of)\s+[a-z ,\-]+[.!]?',text.strip(),re.I):
            return {'text':'How many grams did you eat, what preparation (raw, cooked or as sold), and which meal and date?', 'draft':None,'evidence':[]}
        return None
    food=m['food'].strip()
    if resolver is not None:
        from .food_resolver import PLACEHOLDER
        if PLACEHOLDER.fullmatch(food):
            return {'text':'Which specific food did you eat? Please include its name and whether it was raw, cooked or as sold.','draft':None,'evidence':[]}
    # Do not treat negation, conditional requests, or multiple foods as one.
    if re.search(r"\b(?:and|or|not|without|with|if|plus|except|instead)\b",food,re.I): return None
    out=lambda msg, evidence=(): {'text':msg,'draft':None,'evidence':list(evidence)}
    grams=float(m['grams'])
    if not 0.01<=grams<=10000: return out('Enter a valid quantity in grams.')
    day=m['day'].lower()
    if day=='today': day=tools.today()
    elif day=='yesterday': day=(date.fromisoformat(tools.today())-timedelta(days=1)).isoformat()
    try: tools._day(day)
    except ValueError: return out('Enter a valid date that is not in the future.')
    if resolver is not None:
        from .food_resolver import requested_preparation
        prep=requested_preparation(food)
        if prep is None: return out('Please specify whether the food was raw, cooked or as sold.')
        return resolver.resolve(day,m['meal'].lower(),[{'query':food,'preparation':prep,'grams':grams}])
    matches=food_matches(tools.n.catalog(),food)
    if not matches:
        return out('No matching cached food was found. Add the correct food in Nutrition → Food catalog (USDA or manual), then retry.')
    # Exact name may disambiguate, but never silently choose a preparation.
    exact=[r for r in matches if r['name'].casefold()==food.casefold()]
    if exact: matches=exact
    evidence=[{'tool':'foods','result':matches[:15]}]
    if len(matches)!=1:
        names='\n'.join(f"- {r['name']} ({r['preparation']}, {r['source']})" for r in matches[:8])
        return out('I found multiple matches. Please repeat the request with the exact food name and preparation, or select the food on the Nutrition page.\n'+names,evidence)
    row=matches[0]
    if row['preparation']=='unknown' or not re.search(r"\b(?:raw|cooked|as sold)\b",food,re.I):
        return out(f"Please specify the preparation for {row['name']} (raw, cooked or as sold), or select it in Nutrition.",evidence)
    result=tools.preview_meal(day,m['meal'].lower(),[{'food_id':row['id'],'grams':grams}])
    return {'text':'Review your meal below. Nothing has been logged yet.','draft':result['draft'],'evidence':evidence}
