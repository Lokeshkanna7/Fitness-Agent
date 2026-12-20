"""Shared in-memory key across Streamlit pages, or use USDA_API_KEY."""
import os
import streamlit as st

def key_input(page):
    key='usda_key_'+page
    shared='usda_key_session'
    if shared not in st.session_state:
        st.session_state[shared]=os.getenv('USDA_API_KEY','')
    if key not in st.session_state:
        st.session_state[key]=st.session_state[shared]
    def sync():
        st.session_state[shared]=st.session_state[key]
        other='usda_key_nutrition' if page=='coach' else 'usda_key_coach'
        st.session_state.pop(other,None)
    st.text_input('USDA API key',key=key,type='password',on_change=sync)
    return st.session_state[shared].strip()
