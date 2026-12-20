"""Reusable logged-data visuals for Progress and the latest AI Coach report."""
import altair as alt
import pandas as pd
import streamlit as st
from .service import LABELS

def nutrient_chart(report,n):
    rows=[{'Date':d['day'],'Logged':d['nutrition'][n]['value'],'Saved target':d['nutrition'][n]['target']} for d in report['daily']]
    if not any(x['Logged'] is not None for x in rows):
        st.info(f"No complete recorded values for {LABELS[n]} in this window. Choose another ending date or log and confirm food entries.")
        return
    df=pd.DataFrame(rows)
    x=alt.X('Date:O',sort=[d['Date'] for d in rows],axis=alt.Axis(labelAngle=-35),title=None)
    base=alt.Chart(df).encode(x=x)
    bars=base.mark_bar(color='#249e84',cornerRadiusTopLeft=3,cornerRadiusTopRight=3).encode(y=alt.Y('Logged:Q',title=LABELS[n]),tooltip=['Date:O',alt.Tooltip('Logged:Q',format='.1f')])
    points=base.mark_point(color='#249e84',filled=True,size=36).encode(y='Logged:Q',tooltip=['Date:O',alt.Tooltip('Logged:Q',format='.1f')])
    layers=[bars,points]
    if df['Saved target'].notna().any():
        layers.append(base.mark_point(color='#e39b36',shape='diamond',filled=True,size=70).encode(y='Saved target:Q',tooltip=['Date:O',alt.Tooltip('Saved target:Q',format='.1f')]))
    st.altair_chart(alt.layer(*layers).properties(height=235),use_container_width=True)
    st.caption('Green = recorded amount; amber diamonds = saved target (where available). Missing or incomplete logged amounts are not plotted; target markers may still appear on those dates. Logs may be incomplete even on a recorded date.')

def training_chart(report):
    groups=report['current']['workout']['muscle_groups']
    if not groups:
        st.info('No workout sets recorded in the selected seven days.')
        return
    rows=pd.DataFrame([{'Primary group':k,'Recorded sets':v} for k,v in groups.items()])
    chart=alt.Chart(rows).mark_bar(color='#249e84',cornerRadiusEnd=4).encode(
        y=alt.Y('Primary group:N',sort='-x',title=None),
        x=alt.X('Recorded sets:Q',axis=alt.Axis(tickMinStep=1)),
        tooltip=['Primary group:N','Recorded sets:Q']
    ).properties(height=max(150,32*len(rows)))
    st.altair_chart(chart,use_container_width=True)

def observation_chart(report,key,label):
    rows=[{'Date':d['day'],label:d[key]} for d in report['daily']]
    if not any(x[label] is not None for x in rows):
        st.info(f'No {label.lower()} records in this window.')
        return
    df=pd.DataFrame(rows)
    chart=alt.Chart(df).mark_point(color='#249e84',filled=True,size=80).encode(
        x=alt.X('Date:O',sort=[d['Date'] for d in rows],axis=alt.Axis(labelAngle=-35),title=None),
        y=alt.Y(field=label,type='quantitative',scale=alt.Scale(zero=key!='weight_kg'),title=label),
        tooltip=['Date:O',alt.Tooltip(field=label,type='quantitative',format='.1f')]
    ).properties(height=215)
    st.altair_chart(chart,use_container_width=True)
    st.caption('Only recorded dates are plotted; blank dates are unknown.')

def coach_charts(report):
    st.subheader('Charts for the latest weekly report')
    w=report['current']; st.caption(f"{w['start']} – {w['end']} · Current saved records for the report dates")
    nutrient=st.selectbox('Chart nutrient',list(LABELS),format_func=LABELS.get,key='coach_chart_nutrient')
    nutrient_chart(report,nutrient)
    st.subheader('Recorded sets by muscle group')
    training_chart(report)
    left,right=st.columns(2)
    with left:
        st.subheader('Weight'); observation_chart(report,'weight_kg','Weight (kg)')
    with right:
        st.subheader('Steps'); observation_chart(report,'steps','Steps')
