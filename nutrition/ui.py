import os
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import streamlit as st
from database.connection import engine_for
from database.repositories import Repository,NUTRIENTS
from calculations.profile_service import ProfileService
from .service import NutritionService
from .usda import search
from .credentials import key_input

@st.cache_resource
def get_repo(): return Repository(engine_for(Path(__file__).resolve().parents[1]/'data'/'fitness.db'))

def render():
    repo=get_repo(); service=NutritionService(repo); profile=ProfileService(repo).load()
    st.title('Nutrition'); st.caption('Phase 3 · Local food catalog and meal tracking')
    if not profile: st.info('Save your profile first.'); return
    user=profile['user_id']; today=datetime.now(ZoneInfo('America/Chicago')).date()
    day=st.date_input('Log / review date',today).isoformat()
    labels=dict(calories='Calories (kcal)',protein_g='Protein (g)',carbs_g='Carbs (g)',fat_g='Fat (g)',fiber_g='Fiber (g)')
    for col,(n,v) in zip(st.columns(5),service.summary(user,day).items()):
        col.metric(labels[n],f"{v['known_total']:.1f}")
        col.caption(f"Target: {v['target']:.1f}" if v['target'] is not None else 'No target')
        col.caption(f"Remaining: {v['remaining']:.1f}" if v['remaining'] is not None else 'Remaining unknown')
        if v['missing_count']: col.caption(f"Incomplete: {v['missing_count']} missing")
    catalog,log,history=st.tabs(['Food catalog','Log meal','History'])
    prep=['raw','cooked','as_sold','unknown']
    with catalog:
        with st.expander('Add food manually'):
            with st.form('manual_food'):
                name=st.text_input('Food name'); p=st.selectbox('Preparation',prep); basis=st.number_input('Reference serving (g)',min_value=0.01,value=100.)
                calories=st.number_input('Calories in reference serving',min_value=0.,value=None)
                fields={n:st.text_input(labels[n]+' (blank if unknown)') for n in NUTRIENTS[1:]}
                if st.form_submit_button('Save food'):
                    try: service.cache(name,p,basis,calories,**{n:float(v) if v.strip() else None for n,v in fields.items()}); st.success('Food saved')
                    except ValueError as e: st.error(str(e))
        with st.expander('Search USDA (optional internet access)'):
            key=key_input('nutrition'); q=st.text_input('Search query')
            if st.button('Search USDA'):
                st.session_state.pop('usda_results',None)
                try: st.session_state.usda_results=search(q,key)
                except (ValueError,RuntimeError) as e: st.error(str(e))
            results=st.session_state.get('usda_results',[])
            if results:
                idx=st.selectbox('Review food match',range(len(results)),format_func=lambda i:results[i]['name']); food=results[idx]; st.write(food)
                p=st.selectbox('Confirm preparation',prep,key='usda_prep')
                if st.button('Cache selected food'): service.cache(**food,preparation=p); st.success('Cached locally')
        query=st.text_input('Filter cached foods'); st.dataframe(service.catalog(query))
    with log:
        foods={f['id']:f for f in service.catalog()}; draft=st.session_state.setdefault('meal_draft',[])
        if foods:
            with st.form('add_item'):
                fid=st.selectbox('Food',list(foods),format_func=lambda k:f"{foods[k]['name']} · {foods[k]['preparation']}")
                grams=st.number_input('Consumed grams',min_value=0.01,value=100.)
                if st.form_submit_button('Add to draft'): draft.append((fid,grams)); st.session_state.pop('meal_preview',None)
        else: st.info('Add or cache a food first.')
        st.write([{'food':foods[f]['name'],'grams':g} for f,g in draft if f in foods]); kind=st.selectbox('Meal type',['breakfast','lunch','dinner','snack','other'])
        if st.button('Clear draft'): draft.clear(); st.session_state.pop('meal_preview',None); st.rerun()
        if st.button('Preview meal',disabled=not draft):
            try: st.session_state.meal_preview=repo.preview_meal(user,day,kind,draft)
            except ValueError as e: st.error(str(e))
    with history:
        source_day=st.date_input('History date',today,key='history_day').isoformat()
        for meal in service.history(user,source_day):
            with st.expander(f"{meal['meal_type']} · {meal['logged_at']}"):
                for entry in meal['items']:
                    st.write({k:entry[k] for k in ('name','preparation','quantity_g',*NUTRIENTS)})
                    grams=st.number_input('Correct quantity (g)',min_value=0.01,value=float(entry['quantity_g']),key='g'+entry['id'])
                    if st.button('Save quantity',key='edit'+entry['id']): service.edit_quantity(user,entry['id'],grams); st.rerun()
                if st.button('Repeat on selected log date',key='repeat'+meal['id']): st.session_state.meal_preview=service.repeat(user,meal['id'],day)
                confirmed=st.checkbox('Confirm deletion',key='check'+meal['id'])
                if st.button('Delete meal',key='del'+meal['id'],disabled=not confirmed): service.delete_meal(user,meal['id']); st.rerun()
    if 'meal_preview' in st.session_state:
        action,payload=st.session_state.meal_preview
        st.subheader('Pending meal confirmation'); st.write(payload['day'],payload['meal_type']); st.dataframe(payload['items'])
        st.write({labels[n]:sum(x[n] for x in payload['items']) if all(x[n] is not None for x in payload['items']) else 'Incomplete' for n in NUTRIENTS})
        if st.button('Confirm and save meal'):
            try: repo.confirm_meal(user,action); st.session_state.pop('meal_preview'); st.session_state['meal_draft']=[]; st.rerun()
            except ValueError as e: st.error(str(e))
        if st.button('Discard preview'): st.session_state.pop('meal_preview'); st.rerun()
