"""Ewha Bank: frozen BERT routing results, presented without retraining."""
import base64
import streamlit as st
from pathlib import Path
from deployment import ensure_assets
try:
    ensure_assets(Path(__file__).resolve().parent)
except Exception:
    import logging
    logging.exception('Cloud asset preparation failed')
    st.error('데모 준비 중 문제가 발생했습니다. 잠시 후 페이지를 새로고침해 주세요.')
    st.stop()
import data_access as data
from replay_ui import render_replay
from live_ui import render_live

logo_url = 'data:image/png;base64,' + base64.b64encode((data.ROOT/'assets'/'ewha_symbol.png').read_bytes()).decode('ascii')

st.set_page_config(page_title='이화은행 | 문의 배정 시연',page_icon='🌿',layout='wide',initial_sidebar_state='collapsed')
st.markdown('''<style>
.stApp {background:#f6f8fa;color:#172d35;}
.block-container {max-width:1440px;padding-top:4.8rem;padding-bottom:3rem;}
[data-testid="stSidebar"],[data-testid="collapsedControl"],[data-testid="stSidebarCollapsedControl"] {display:none !important;}
h1,h2,h3 {letter-spacing:-.035em;word-break:keep-all;overflow-wrap:break-word;}
.hero {background:linear-gradient(120deg,#103f3b,#176251);border-radius:18px;padding:28px 32px;color:white;margin-bottom:22px;}
.hero .eyebrow {font-size:13px;letter-spacing:.15em;color:#a4ddd0;font-weight:600;}
.brand-row {display:flex;align-items:center;gap:18px;margin-bottom:16px;}
.brand-symbol {display:flex;align-items:center;justify-content:center;background:#fff;border-radius:12px;width:76px;height:76px;flex:0 0 76px;}
.brand-symbol img {display:block;width:60px;height:auto;}
.brand-name {font-size:24px;font-weight:700;letter-spacing:.09em;line-height:1.2;}
.brand-note {font-size:13px;letter-spacing:.06em;color:#bbdbd0;margin-top:7px;}
.hero h1 {font-size:32px;color:white;margin:5px 0 8px;padding:0;}
.hero h1 span {display:inline-block;}
.hero p {font-size:16px;margin:0;color:#e1f0eb;line-height:1.6;}
.tags {margin-top:18px;display:flex;gap:9px;flex-wrap:wrap;}
.tag {font-size:13px;border:1px solid #72a89a;border-radius:20px;padding:5px 12px;color:#e6f5ef;}
.policy {border:1px solid #dce5e9;background:white;border-radius:14px;padding:20px 22px;min-height:165px;margin-bottom:12px;}
.policy.best {border:2px solid #16816a;background:#f1fbf7;}
.policy .name {font-size:16px;font-weight:700;color:#28464c;}
.best-label {display:inline-block;margin-left:7px;padding:3px 8px;border-radius:20px;background:#d9f1e7;color:#12634f;font-size:12px;}
.policy .amount {font-size:34px;font-weight:700;letter-spacing:-.04em;margin:10px 0 2px;}
.policy .sub {font-size:14px;color:#4a616a;line-height:1.6;}
.small-label {font-size:14px;color:#597078;margin-top:6px;}
.quote {background:white;border-left:4px solid #16816a;border-radius:0 12px 12px 0;padding:19px 23px;font-size:21px;line-height:1.65;margin:12px 0;overflow-wrap:anywhere;}
.path-step {font-size:15px;line-height:1.55;padding:10px 12px;border-left:3px solid #9bc8bb;background:#f4f8f7;margin:6px 0;overflow-wrap:anywhere;}
.route-name {font-size:21px;font-weight:700;color:#12634f;margin:8px 0 14px;}
.penalty-sum {background:#eaf5ef;border:1px solid #c9e4d7;border-radius:12px;padding:17px 20px;font-size:20px;font-weight:700;text-align:center;color:#17483f;margin:4px 0 18px;}
.penalty-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;}
.penalty-card {background:white;border:1px solid #dce6e3;border-radius:14px;padding:22px;min-width:0;}
.penalty-card h4 {font-size:20px;color:#17483f;margin:0 0 7px;padding:0;}
.penalty-card h4 small {font-size:14px;font-weight:400;color:#61767d;}
.penalty-card p {font-size:16px;line-height:1.65;margin:0 0 14px;}
.penalty-card .formula {background:#f0f5f3;border-radius:9px;padding:13px 15px;font-size:16px;font-weight:600;line-height:1.7;margin:12px 0;overflow-wrap:anywhere;}
.penalty-card .detail {font-size:14px;color:#536d74;line-height:1.65;margin:9px 0;}
.penalty-card ul {padding-left:20px;margin:12px 0;font-size:15px;line-height:1.8;}
.penalty-card table {width:100%;border-collapse:collapse;margin:14px 0;font-size:14px;}
.penalty-card th,.penalty-card td {padding:10px 6px;border-bottom:1px solid #e1e9e5;text-align:left;vertical-align:top;}
.penalty-card th {font-weight:600;color:#49636a;}
.penalty-card th:not(:first-child),.penalty-card td:not(:first-child) {white-space:nowrap;}
.penalty-note {padding:14px 2px 0;font-size:14px;color:#536d74;line-height:1.7;}
.penalty-note strong {color:#294c48;}
[data-testid="stMetricValue"] {font-size:26px;}
[data-baseweb="tab-list"] {gap:24px;margin-bottom:14px;}
[data-baseweb="tab"] {font-size:16px;padding-left:3px;padding-right:3px;}
@media(max-width:700px){.hero{padding:20px}.hero h1{font-size:26px}.quote{font-size:18px}.block-container{padding-top:4.5rem}.penalty-grid{grid-template-columns:1fr}.penalty-card{padding:16px}.penalty-sum{font-size:18px;padding:14px 10px}}
</style>''',unsafe_allow_html=True)

@st.cache_data(show_spinner=False)
def verify(bundle_fingerprint):
    return data.verify_files()

try:
    verify(data.refresh_bundle())
    frozen=data.read_json('frozen_thresholds.json')
except Exception as exc:
    st.error(f'저장된 결과를 불러오지 못했습니다. ZIP 전체를 같은 폴더에 풀었는지 확인하세요.\n\n{exc}')
    st.stop()

env=data.PRIMARY
st.markdown(f'''<div class="hero"><div class="brand-row"><div class="brand-symbol"><img src="{logo_url}" alt="이화여자대학교 심벌마크"></div><div><div class="brand-name">EWHA BANK</div><div class="brand-note">이화은행 · 문의 배정 데모</div></div></div>
<h1><span>문의에 맞는 연결,</span> <span>이화은행</span></h1><p>문의 내용을 분석해 알맞은 상담 담당자에게 연결합니다.</p>
<div class="tags"><span class="tag">최종 선정 BERT 모델</span>
<span class="tag">세부 의도·대분류 기반 배정</span></div></div>''',unsafe_allow_html=True)

live,replay=st.tabs(['직접 문의 입력','문의 배정 시연'])

with live:
    render_live(env, frozen)

with replay:
    render_replay(env, frozen)

st.divider()
st.caption('EWHA BANK · 수업 프로젝트를 위한 가상 은행 데모')
