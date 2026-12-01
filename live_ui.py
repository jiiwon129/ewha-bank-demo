"""New inquiry demonstration: predictions and proposed routes, no fabricated truth."""
import html
import json
import time

import pandas as pd
import streamlit as st

import data_access as data
import live_inference as inference
from replay_ui import CSS, focus_scene


SELECTED_POLICY = 'P3'


EXAMPLES = {
    '카드 분실': 'I lost my bank card on the train this morning. What should I do?',
    '송금 지연': 'I sent money to my friend yesterday, but it has not arrived yet.',
    '카드 배송': 'I ordered a new card last week. How can I check when it will arrive?',
}


def clear_live():
    st.session_state.pop('live_result', None)
    st.session_state.pop('live_focus_result', None)


def set_example(name):
    st.session_state.live_text = EXAMPLES[name]
    clear_live()


def planned_steps(result, policy, env):
    route = policy['route']
    steps = ['새 문의 접수', 'BERT 의도 분석 및 배정 기준 확인']
    if policy['priority']:
        steps.append('즉시 확인 표시 유지')
    if route == 'central':
        steps += ['중앙 배정 담당자에게 전달', '담당자가 문의를 확인한 뒤 전문 담당자를 정함']
    elif route == 'fine':
        steps += [f"세부 의도 담당: {result['predicted_intent']}", '전문 상담원이 문의를 확인하고 처리']
    else:
        steps += [f"부서 연결: {data.department(policy['department_id'])}",
                  '부서 상담원이 상세 문의 확인',
                  '부서 상담원이 직접 처리하거나 부서 내 전문 담당자에게 전달']
    return steps


def live_tracker(step_count=0, complete=False):
    labels = ('접수', '분석', '배정 제안')
    active = min(max(step_count - 1, 0), len(labels) - 1)
    chips = []
    for index, label in enumerate(labels):
        done = complete or index < active
        state = 'done' if done else ('active' if index == active else '')
        chips.append(f'<span class="replay-chip {state}">{label}</span>')
    return '<div class="replay-tracker">' + ''.join(chips) + '</div>'


def live_card(result, policy, env, step_count=None):
    steps = planned_steps(result, policy, env)
    animated = step_count is not None
    shown = steps[:step_count] if animated else steps
    items = []
    for index, step in enumerate(shown):
        current = animated and index == len(shown)-1
        items.append(f'<div class="replay-step{" current" if current else ""}">'
                     f'<span class="step-mark">{"●" if current else "✓"}</span>'
                     f'<span>{html.escape(step)}</span></div>')
    target = '중앙 배정 담당자' if policy['route']=='central' else data.department(policy['department_id'])
    status = f'연결 과정 {len(shown)} / {len(steps)}' if animated else '예측 경로'
    anchor = ' id="ewha-live-active"' if animated else ''
    priority = '<p><b>즉시 확인 대상 표시</b></p>' if policy['priority'] else ''
    return (f'<div{anchor} class="replay-stage{" active" if animated else ""}">'
            f'<div class="stage-eyebrow">{data.policy_name(policy["policy"])} · {status}</div><h3>{data.ROUTES[policy["route"]]}</h3>'
            f'<p><b>{html.escape(target)}</b></p><p>{html.escape(policy["reason"])}</p>'
            f'{priority}{"".join(items)}</div>')


def render_live(env, frozen):
    st.markdown(CSS+'<style>#ewha-live-active,#ewha-live-result{scroll-margin-top:76px}</style>', unsafe_allow_html=True)
    st.markdown('### 세부 의도·대분류 기반 배정')
    st.caption('Policy 3 · 최종 선정 BERT 모델')
    st.write('세부 의도가 확실하면 담당자에게, 부서까지만 확실하면 해당 부서로 연결합니다. 그 외에는 중앙 담당자가 확인합니다.')
    try:
        inference.verification()
    except RuntimeError as exc:
        st.info(str(exc))
        return

    for col, name in zip(st.columns(3), EXAMPLES):
        with col:
            st.button(name, on_click=set_example, args=(name,), key='example_'+name, use_container_width=True)
    text = st.text_area('영어 문의', key='live_text', height=120, max_chars=1000,
                        placeholder='예: I lost my bank card. What should I do?', on_change=clear_live)
    col, speed_col = st.columns([2,1])
    with col:
        start = st.button('새 문의 배정 시작', type='primary', key='start_live', use_container_width=True)
    with speed_col:
        speed = st.selectbox('새 문의 재생 속도', ['보통','빠르게','바로 결과'], key='live_speed', label_visibility='collapsed')

    result = st.session_state.get('live_result')
    if result is not None and (result['text'] != text.strip() or result['environment'] != env
                               or result.get('result_bundle_id') != data.bundle_id()):
        clear_live()
        result = None
    if start:
        clear_live()
        try:
            with st.spinner('최종 선정 BERT 모델이 문의를 분석하고 있습니다.'):
                result = inference.predict_text(text, env)
        except ValueError as exc:
            st.warning(str(exc))
            return
        except (RuntimeError, OSError) as exc:
            st.error(str(exc))
            return
        st.session_state.live_result = result
    if result is None:
        st.markdown('<div class="replay-stage waiting"><div class="stage-eyebrow">새 문의 입력</div>'
                    '<h3>Try your own inquiry</h3><p>영어로 문의를 입력하고 배정을 시작하세요.</p></div>', unsafe_allow_html=True)
        return

    policy = next(item for item in result['policies'] if item['policy'] == SELECTED_POLICY)
    st.markdown(f'<div class="quote">{html.escape(result["text"])}</div>', unsafe_allow_html=True)
    a,b = st.columns(2)
    with a:
        st.metric('세부 의도 확신도', f'{result["fine_confidence"]:.1%}')
        st.write(f'예측 의도: **{result["predicted_intent"]}**')
    with b:
        st.metric('대분류 확신도', f'{result["department_confidence"]:.1%}')
        st.write(f'예측 부서: **{data.department(result["predicted_department"])}**')
    if result['predicted_fine_department'] != result['predicted_department']:
        st.caption('세부 의도의 소속 부서와 대분류 예측이 다릅니다. 세부 의도로 연결할 때는 해당 의도의 담당 부서를 따릅니다.')
    if result['guard_flag']:
        st.info('즉시 확인 대상 · 중앙 담당자에게 우선 연결합니다.')
    elif result['top_immediate']:
        st.info('즉시 확인 대상 · 담당 상담원에게 우선 확인 표시를 전달합니다.')

    progress, trail, stage, focus = st.empty(), st.empty(), st.empty(), st.empty()
    if start and speed != '바로 결과':
        steps = planned_steps(result, policy, env)
        wait = .65 if speed == '보통' else .16
        for step_count, step in enumerate(steps, 1):
            trail.markdown(live_tracker(step_count), unsafe_allow_html=True)
            stage.markdown(live_card(result,policy,env,step_count), unsafe_allow_html=True)
            if step_count == 1:
                with focus.container():
                    focus_scene('ewha-live-active')
            progress.progress(step_count/len(steps), text=step)
            time.sleep(wait)
        stage.empty()
    progress.empty()
    trail.markdown(live_tracker(complete=True), unsafe_allow_html=True)
    st.markdown('<div id="ewha-live-result"></div>', unsafe_allow_html=True)
    st.markdown('### 배정 결과')
    st.markdown(live_card(result,policy,env), unsafe_allow_html=True)
    st.caption('신규 문의는 배정 경로를 보여줍니다. 시간·비용 비교는 정답이 있는 저장 사례에서 제공합니다.')
    with st.expander('예측 후보와 적용한 기준'):
        top = pd.DataFrame(result['top_intents']).rename(columns={'intent':'예측 후보','probability':'확신도'})
        top['확신도'] = top['확신도'].map(lambda p:f'{p:.2%}')
        st.dataframe(top, hide_index=True, use_container_width=True)
        thresholds = data.threshold_rows(env)
        thresholds = thresholds.loc[thresholds['정책'].eq(data.policy_name(SELECTED_POLICY))]
        st.dataframe(thresholds.drop(columns=['Validation 총 페널티 ($/1,000건)']), hide_index=True, use_container_width=True)
        st.caption('확신도는 확률 보정된 예측 확률이며, 배정 기준은 Validation에서 선정한 고정값입니다.')
    export_result = {**result, 'selected_policy': SELECTED_POLICY, 'policies': [policy]}
    st.download_button('새 문의 배정 결과 JSON 저장',json.dumps(export_result,ensure_ascii=False,indent=2).encode('utf-8'),
                       file_name='ewha_new_inquiry_routing.json',mime='application/json',key='download_live')
    if start:
        with focus.container():
            focus_scene('ewha-live-result')
