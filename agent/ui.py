import streamlit as st
from nutrition.ui import get_repo
from calculations.profile_service import ProfileService
from .provider import OllamaProvider
from .tools import Tools
from .assistant import Agent
from .food_resolver import FoodResolver
from nutrition.credentials import key_input
from .reliability import public_text
from database.repositories import NUTRIENTS
from .memory import Memory

def render():
    st.title('AI Coach'); st.caption('Local Ollama · review all writes before saving')
    r=get_repo(); profile=ProfileService(r).load()
    if not profile: st.info('Save your profile first.'); return
    u=profile['user_id']; memory=Memory(r,u)
    model=st.selectbox('Local model',['qwen3:4b','qwen3:8b'])
    with st.expander('USDA food lookup settings'):
        api_key=key_input('coach')
        st.caption('Only food search terms are sent to USDA. The key stays in this browser session or your local environment.')
    sessions=memory.sessions()
    if not sessions: memory.new(); sessions=memory.sessions()
    session_key='coach_session_'+u
    ids=[x['id'] for x in sessions]
    if st.session_state.get(session_key) not in ids: st.session_state[session_key]=ids[0]
    if st.button('New conversation'):
        st.session_state[session_key]=memory.new()
        st.session_state.pop('coach_evidence_'+u,None)
        st.rerun()
    labels={x['id']:x['created_at'][:19].replace('T',' ')+' UTC' for x in sessions}
    sid=st.selectbox('Conversation',ids,format_func=lambda k:labels[k],key=session_key)
    tools=Tools(r,u,sid); resolver=FoodResolver(tools,api_key)
    with st.expander('Manage chat memory'):
        st.caption('Saved conversation messages and unconfirmed actions are stored locally. The model receives only the last eight messages.')
        st.caption('Deleting conversations cancels pending actions and removes chat content, not your confirmed fitness records or cached foods. Existing backups retain old data.')
        approved=st.checkbox('Confirm chat history deletion',key='delete_chat_'+sid)
        c1,c2=st.columns(2)
        if c1.button('Delete this conversation',disabled=not approved):
            memory.delete(sid); st.session_state.pop('coach_evidence_'+u,None); st.rerun()
        if c2.button('Delete all conversations',disabled=not approved):
            memory.delete(); st.session_state.pop('coach_evidence_'+u,None); st.rerun()
    history=memory.history(sid)
    def save(role,content): memory.save(sid,role,content)
    pending=memory.pending(sid)
    selection=dict(id=pending['id'],**pending['payload']) if pending and pending['kind']=='selection' else None
    draft=pending if pending and pending['kind']!='selection' else None
    for msg in history:
        if msg['role'] in ('assistant','user'):
            with st.chat_message(msg['role']): st.markdown(public_text(msg['content']) if msg['role']=='assistant' else msg['content'])
    if selection:
        st.subheader('Choose food matches')
        st.caption(f"{selection['day']} · {selection['meal_type'].title()}")
        indices=[]
        for j,group in enumerate(selection['groups']):
            st.write(f"{group['grams']:g} g · {group['query']} · requested preparation: {group['preparation']}")
            choices=group['choices']
            def label(i):
                c=choices[i]; f=c['food']
                return f"{f['name']} — {f['source']} ({f['calories']:g} kcal / {f['basis_g']:g} g)"
            idx=st.selectbox('Select matching food',list(range(len(choices))),format_func=label,index=None,key=f"choice_{selection['id']}_{j}")
            indices.append(idx)
            if idx is not None:
                x=choices[idx]['food']
                st.write({k:x.get(k) for k in ('name','source','source_key','basis_g',*NUTRIENTS)})
        approval=st.checkbox('I verified the selected foods, preparation and reference quantities.',key='approve_'+selection['id'])
        a,b=st.columns(2)
        if a.button('Use selected foods and preview',key='select_'+selection['id'],disabled=not approval or any(i is None for i in indices)):
            try:
                resolver.select(selection,indices)
                save('assistant','Selected foods are ready for meal review. No meal has been logged.')
                st.rerun()
            except Exception:
                st.error('Could not prepare the selected foods. Cancel and retry; no meal confirmation occurred.')
        if b.button('Cancel food selection',key='cancel_selection_'+selection['id']):
            tools.cancel({'id':selection['id'],'kind':'selection'}); save('assistant','Food selection cancelled.'); st.rerun()
    if draft:
        st.warning('Pending review. Check quantities, date and units. Drafts are saved locally and expire after 30 minutes.')
        p=draft['payload']; st.caption(f"Date: {p['day']}")
        if draft['kind']=='meal':
            st.subheader(p['meal_type'].title())
            st.dataframe([{ 'Food':x['name'], 'Preparation':x['preparation'], 'Grams':x['quantity_g'], 'Source':x['source'], **{n: x[n] for n in NUTRIENTS}} for x in p['items']],hide_index=True)
            for col,n,label in zip(st.columns(5),NUTRIENTS,['Calories (kcal)','Protein (g)','Carbs (g)','Fat (g)','Fiber (g)']):
                values=[x[n] for x in p['items']]
                col.metric(label, f"{sum(v for v in values if v is not None):.1f}" if all(v is not None for v in values) else 'Incomplete')
        elif draft['kind']=='workout':
            st.dataframe([{'Exercise':x['name'],'Reps':x['reps'],'Load (kg)':x['load_kg']} for x in p['items']],hide_index=True)
        elif draft['kind']=='weight': st.metric('Weight (kg)',p['kg'])
        elif draft['kind']=='steps': st.metric('Total steps',p['steps'])
        a,b=st.columns(2)
        if a.button('Confirm and save',key='confirm_'+draft['id']):
            try:
                tools.confirm(draft); save('assistant','Confirmed and saved '+draft['kind']+'.'); st.rerun()
            except Exception: st.error('Could not confirm. Check the draft or cancel and retry.')
        if b.button('Cancel draft',key='cancel_'+draft['id']):
            tools.cancel(draft); save('assistant','Draft cancelled.'); st.rerun()
    text=st.chat_input('Ask about your nutrition or log a workout',disabled=bool(draft or selection),max_chars=4000)
    if text:
        save('user',text)
        try:
            with st.spinner('Finding food or running local model...'): result=Agent(OllamaProvider(model),tools,resolver).run(text,history[-8:])
            save('assistant',result['text']); st.session_state['coach_evidence_'+u]={'session':sid,'results':result['evidence']}
            st.rerun()
        except Exception: st.error('Local model unavailable or request failed. Check Ollama is running and selected model is installed. No automatic confirmation occurred.')
    evidence=st.session_state.get('coach_evidence_'+u,{})
    if evidence.get('session')==sid and evidence.get('results'):
        weekly=next((x['result'] for x in reversed(evidence['results']) if x.get('tool')=='weekly_progress' and 'current' in x.get('result',{})),None)
        if weekly:
            from progress.service import ProgressService
            from progress.charts import coach_charts
            coach_charts(ProgressService(r,u).report(weekly['current']['end']))
        with st.expander('Last tool results (source data)'): st.json(evidence['results'])
