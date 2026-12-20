import streamlit as st
st.set_page_config(page_title='AI Fitness Agent',page_icon='🏋️',layout='wide')
page=st.sidebar.radio('Navigation',['Profile','Nutrition','Workouts & activity','Progress','AI Coach'])
if page=='Profile':
    import runpy
    from pathlib import Path
    runpy.run_path(str(Path(__file__).with_name('profile_page.py')))
elif page=='Nutrition':
    from nutrition.ui import render
    render()
elif page=='Workouts & activity':
    from fitness.ui import render
    render()
elif page=='Progress':
    from progress.ui import render
    render()
else:
    from agent.ui import render
    render()
