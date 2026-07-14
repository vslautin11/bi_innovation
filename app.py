import streamlit as st
import os
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from utils.ui import load_css, sidebar_logo

st.set_page_config(
    page_title="BI-система инновационной активности регионов РФ",
    page_icon="",
    layout="wide",
    initial_sidebar_state="expanded",
)

load_css()


st.markdown("""
<div class="page-header">
    <div class="page-header-left">
        <div class="page-header-title">BI-система инновационной активности регионов РФ</div>
        <div class="page-header-subtitle">
            Прототип аналитической системы для мониторинга и поддержки принятия решений
        </div>
    </div>
    <span class="page-header-badge">Прототип v0.1</span>
</div>
""", unsafe_allow_html=True)

col1, col2, col3 = st.columns(3)

with col1:
    st.markdown("""
    <div class="card">
        <div class="card-title">Раздел 1</div>
        <div style="font-size:0.88rem;font-weight:600;color:#0f172a;margin-bottom:0.3rem">
            Обзор регионов
        </div>
        <div style="font-size:0.75rem;color:#94a3b8;line-height:1.5">
            Карта РФ, ключевые показатели по регионам, топ-10, сводная таблица
        </div>
    </div>
    """, unsafe_allow_html=True)

with col2:
    st.markdown("""
    <div class="card">
        <div class="card-title">Раздел 2</div>
        <div style="font-size:0.88rem;font-weight:600;color:#0f172a;margin-bottom:0.3rem">
            Анализ регионов и отраслей
        </div>
        <div style="font-size:0.75rem;color:#94a3b8;line-height:1.5">
            Фильтры по округу и ОКВЭД, динамика, сравнения, тепловые карты
        </div>
    </div>
    """, unsafe_allow_html=True)

with col3:
    st.markdown("""
    <div class="card">
        <div class="card-title">Раздел 3</div>
        <div style="font-size:0.88rem;font-weight:600;color:#0f172a;margin-bottom:0.3rem">
            Поддержка принятия решений
        </div>
        <div style="font-size:0.75rem;color:#94a3b8;line-height:1.5">
            Рекомендации по субсидиям, матрица Леонтьева, прогнозы и сценарии
        </div>
    </div>
    """, unsafe_allow_html=True)