import streamlit as st
from pathlib import Path
import json
from database.connection import engine_for
from database.repositories import Repository
from calculations.engine import ACTIVITY, GOALS, estimate
from calculations.profile_service import ProfileService

@st.cache_resource
def service(): return ProfileService(Repository(engine_for(Path(__file__).parent/'data'/'fitness.db')))
s=service(); saved=s.load() or {}; p=saved.get('profile') or {}; w=saved.get('weight') or {}; g=saved.get('goal') or {}; t=saved.get('target') or {}
st.title('AI Fitness Agent'); st.caption('Phase 2 · Local profile and nutrition targets')
st.info('Estimates for adults, not medical advice. Not intended for pregnancy, eating disorders or medical nutrition needs. No AI or external services are called.')
with st.form('profile'):
    a,b=st.columns(2)
    age=a.number_input('Age',18,100,int(p.get('age',25)))
    height=a.number_input('Height (cm)',120.,230.,float(p.get('height_cm',170)))
    weight=b.number_input('Weight (kg)',30.,300.,float(w.get('weight_kg',65)))
    sex=b.selectbox('Mifflin–St Jeor equation coefficient',['male','female'],index=int(p.get('equation_sex')=='female'))
    activity=st.selectbox('Activity level',list(ACTIVITY),index=min(range(len(ACTIVITY)),key=lambda i:abs(list(ACTIVITY.values())[i]-p.get('activity_factor',1.2))))
    goal=st.selectbox('Goal',list(GOALS),index=list(GOALS).index(g.get('goal_type','maintain')))
    preferences=st.text_area('Dietary preferences',json.loads(p.get('preferences','{}')).get('diet',''))
    preview=st.form_submit_button('Calculate preview')
if preview:
    st.session_state.pop('preview',None)
    try:
        args=dict(age=age,weight_kg=weight,height_cm=height,equation_sex=sex,activity_factor=ACTIVITY[activity],goal=goal)
        st.session_state.preview=(args,preferences,estimate(**args))
    except ValueError as e: st.error(str(e))
if 'preview' in st.session_state:
    args,prefs,v=st.session_state.preview
    st.subheader('Calculated preview'); st.caption(f"{args['weight_kg']} kg · {args['height_cm']} cm · {args['goal']} · activity × {args['activity_factor']}")
    for col,k,label in zip(st.columns(4),['bmi','bmr','tdee','calories'],['BMI','BMR (kcal)','Maintenance (kcal)','Target (kcal)']): col.metric(label,f'{v[k]:.1f}')
    for col,k in zip(st.columns(4),['protein_g','carbs_g','fat_g','fiber_g']): col.metric(k.replace('_g','').title()+' (g)',f'{v[k]:.1f}')
    if st.button('Save this preview locally'):
        try:
            s.save(**args,preferences=prefs); del st.session_state.preview; st.success('Profile and targets saved.'); t=s.load()['target']
        except (ValueError,RuntimeError) as e: st.error(str(e))
if t:
    st.subheader('Saved daily targets'); st.write({k:t[k] for k in ('effective_date','calories','protein_g','carbs_g','fat_g','fiber_g')})
