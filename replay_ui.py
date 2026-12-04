"""Guided presentation of saved rows; never estimates routes, time or risk."""
import html
import json
import time

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import data_access as data


POLICY_DESCRIPTIONS = {
    'P1': '세부 의도 바로 연결',
    'P2': '세부 의도 연결 · 중앙 확인',
    'P3': '세부 의도·대분류 연결 · 중앙 확인',
}
POLICY_EXPLANATIONS = {
    'P1': '가장 가능성 높은 세부 의도의 담당자에게 바로 연결합니다.',
    'P2': '세부 의도가 확실하면 담당자에게, 불확실하면 중앙 담당자에게 연결합니다.',
    'P3': '세부 의도 연결에 대분류 연결을 더한 방식입니다. 부서도 불확실하면 중앙에서 확인합니다.',
}
CASE_GROUP_LABELS = {
    'P3 단독 최저 사례': 'Policy 3의 페널티가 가장 낮은 사례',
    '다른 정책 우위 사례': '다른 정책의 페널티가 더 낮은 사례',
    '전체 문의': '전체 문의',
}
CASE_GROUP_DESCRIPTIONS = {
    'P3 단독 최저 사례': 'Policy 3의 총 페널티가 Policy 1·2 모두보다 낮은 문의입니다.',
    '다른 정책 우위 사례': 'Policy 1 또는 Policy 2의 총 페널티가 Policy 3보다 낮은 문의입니다.',
    '전체 문의': '세 정책의 총 페널티가 같은 문의도 포함합니다.',
}


CSS = '''<style>
.demo-instruction{color:#49666d;font-size:16px;line-height:1.7;margin:0 0 18px}
.policy-guide{height:100%;background:#fff;border:1px solid #dce6e3;border-radius:14px;padding:18px 20px;margin:0 0 12px}
.policy-guide .guide-name{font-size:14px;font-weight:700;color:#176251;margin-bottom:7px}
.policy-guide .guide-title{font-size:16px;font-weight:700;color:#294c48;line-height:1.5;margin-bottom:8px}
.policy-guide p{font-size:14px;color:#526e76;line-height:1.6;margin:0}
.replay-stage{background:#fff;border:1px solid #d7e5e1;border-radius:18px;padding:22px 26px;margin:12px 0}
.replay-stage.active{border:2px solid #19856c;background:#f4fcf8}
#ewha-replay-active,#ewha-replay-result{scroll-margin-top:76px}
.replay-stage.waiting{border-style:dashed;background:#f7faf9;text-align:center;padding:36px 24px}
.replay-stage .stage-eyebrow{font-size:14px;color:#526e76;margin-bottom:8px}
.replay-stage .policy-description{font-size:16px;font-weight:600;color:#176251;margin:0 0 12px}
.replay-stage h3{margin:0 0 12px;font-size:24px;color:#17483f}
.replay-stage p{font-size:16px;line-height:1.65;margin:8px 0;overflow-wrap:anywhere}
.replay-tracker{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.replay-chip{padding:8px 14px;border-radius:24px;background:#eaf0f2;font-size:14px;color:#49636a}
.replay-chip.active{background:#176251;color:white}
.replay-chip.done{background:#ddefe7;color:#185d4c}
.replay-step{display:flex;gap:12px;align-items:flex-start;margin:8px 0;padding:11px 12px;background:#edf4f1;border-radius:10px;font-size:16px;line-height:1.6;overflow-wrap:anywhere}
.replay-step.current{background:#d7eee4;animation:step-enter .3s ease-out}
.replay-step .step-mark{font-weight:700;color:#16816a;min-width:18px}
.replay-outcome{padding:10px 0 0;font-size:14px;color:#49666d;line-height:1.6}
.replay-outcome.warning{color:#915315}
.case-result{background:#fff;border:1px solid #dce6e3;border-radius:16px;padding:20px;margin:8px 0 14px}
.case-result.best{border:2px solid #16816a;background:#f2fbf7}
.case-result .result-name{font-size:16px;font-weight:700;color:#294c48}
.case-result .policy-description{font-size:14px;color:#42665d;line-height:1.6;margin:6px 0}
.case-result .result-route{font-size:14px;color:#5c7478;margin:6px 0 12px}
.case-result .result-total{font-size:32px;font-weight:700;color:#17483f;letter-spacing:-.03em}
.case-result .result-label{font-size:14px;color:#597078;margin:4px 0}
.case-result .result-detail{font-size:16px;line-height:1.9;margin-top:14px;border-top:1px solid #dbe8e2;padding-top:12px}
@keyframes step-enter{from{opacity:.35;transform:translateY(5px)}to{opacity:1;transform:translateY(0)}}
@media(prefers-reduced-motion:reduce){.replay-step.current{animation:none}}
@media(max-width:700px){.replay-stage{padding:18px}.replay-stage h3{font-size:21px}}
</style>'''


def clear_replay():
    """Changing an input invalidates a previously presented case."""
    st.session_state.pop('replay_completed_for', None)
    st.session_state.pop('replay_focus_result', None)


def focus_scene(element_id):
    """Keep a user-started scene in view, including on narrow screens."""
    components.html('''<script>
    (() => {
      const id = ''' + json.dumps(element_id) + ''';
      let observer;
      const reveal = () => {
        const target = window.parent.document.getElementById(id);
        if (!target) return false;
        target.scrollIntoView({block: 'start', behavior: 'instant'});
        return true;
      };
      try {
        if (reveal()) return;
        observer = new MutationObserver(() => { if (reveal()) observer.disconnect(); });
        observer.observe(window.parent.document.body, {childList:true, subtree:true});
        setTimeout(() => observer.disconnect(), 5000);
      } catch (_) { if (observer) observer.disconnect(); }
    })();
    </script>''', height=0, scrolling=False)


def tracker(active=None, complete=False):
    chips = []
    for index, policy in enumerate(data.POLICIES):
        done = complete or (active is not None and index < active)
        state = 'done' if done else ('active' if index == active else '')
        suffix = '완료' if done else ('재생 중' if index == active else '대기')
        chips.append(f'<span class="replay-chip {state}">{data.policy_name(policy)} · {suffix}</span>')
    return '<div class="replay-tracker">' + ''.join(chips) + '</div>'


def outcome_text(row):
    if row.wrong:
        result = '타 부서 오배정 후 중앙으로 돌아가 재배정'
    elif row.same_department_fine_error:
        result = '같은 부서 내 세부 의도 오류로 재작업 발생'
    elif row.route == 'central':
        result = '중앙 확인 후 적절한 담당자에게 연결하는 것으로 가정'
    elif row.route == 'department':
        result = '해당 부서로 정확히 연결'
    else:
        result = '해당 의도의 담당자에게 정확히 연결'
    if row.immediate_miss:
        result += ' · 즉시 확인 누락'
    return result


def policy_card(row, policy, env, visible_steps, complete=False):
    """Reveal the existing recorded path, one step at a time."""
    steps = data.path_steps(row, env)
    state = '' if complete else ' active'
    heading = f'{data.policy_name(policy)} · {data.ROUTES[row.route]}'
    reason = html.escape(data.route_reason(row, policy, env))
    items = []
    for index, step in enumerate(steps[:visible_steps]):
        current = not complete and index == visible_steps - 1
        items.append(f'<div class="replay-step{" current" if current else ""}">'
                     f'<span class="step-mark">{"●" if current else "✓"}</span>'
                     f'<span>{html.escape(step)}</span></div>')
    note = ''
    if complete:
        warning = ' warning' if row.wrong or row.same_department_fine_error or row.immediate_miss else ''
        note = f'<div class="replay-outcome{warning}">{html.escape(outcome_text(row))}</div>'
    progress = '배정 과정 완료' if complete else f'연결 과정 {visible_steps} / {len(steps)}'
    anchor = ' id="ewha-replay-active"' if not complete else ''
    return (f'<div{anchor} class="replay-stage{state}"><div class="stage-eyebrow">{progress}</div>'
            f'<h3>{heading}</h3><div class="policy-description">{POLICY_DESCRIPTIONS[policy]}</div>'
            f'<p>{reason}</p>{"".join(items)}{note}</div>')


def render_prediction(row, frozen):
    st.markdown('#### 최종 선정 BERT 모델의 예측')
    a, b = st.columns(2)
    with a:
        st.metric('세부 의도 확신도', f'{row.fine_confidence:.1%}')
        st.write(f'예측 의도: **{row.predicted_intent}**')
    with b:
        st.metric('대분류 확신도', f'{row.department_confidence:.1%}')
        st.write(f'예측 부서: **{data.department(row.predicted_department)}**')
    if row.predicted_department != row.predicted_fine_department:
        st.caption('대분류는 각 부서에 속한 세부 의도의 확률을 합산해 선택합니다.')
    if row.guard_flag:
        st.info('즉시 확인 대상 · 세 정책 모두 중앙에서 우선 확인합니다.')
    elif row.predicted_intent in frozen['common_guard']['immediate_intents']:
        st.info('즉시 확인 대상 · 담당 상담원에게 우선 확인 표시를 전달합니다.')


def case_comparison(frames, selected):
    """Presentation-only differences. All absolute values come from saved rows."""
    return pd.DataFrame([{
        '정책': data.policy_name(p), '연결': data.ROUTES[frames[p].loc[selected, 'route']],
        '고객 추가 지연 (초)': frames[p].loc[selected, 'delay'],
        '직원 추가 업무 (인·초)': frames[p].loc[selected, 'staff'],
        '기대 재문의 업무 (인·초)': frames[p].loc[selected, 'repeat_staff'],
        '운영비 ($)': frames[p].loc[selected, 'operating'],
        '리스크 ($)': frames[p].loc[selected, 'risk'],
        '총 페널티 ($)': frames[p].loc[selected, 'total'],
    } for p in data.POLICIES])


def comparison_summary(frames, selected):
    """Name both reference policies, including mixed and tied outcomes."""
    reference = frames['P3'].loc[selected, 'total']
    relations = []
    for policy in ('P1', 'P2'):
        difference = reference-frames[policy].loc[selected, 'total']
        relations.append('같' if abs(difference) < 1e-12 else ('낮' if difference < 0 else '높'))
    if relations == ['같', '같']:
        return '이 문의에서는 세 정책의 총 페널티가 같습니다.'
    if relations[0] == relations[1]:
        return f'이 문의에서는 Policy 3의 총 페널티가 Policy 1·2보다 {relations[0]}습니다.'
    first = f'Policy 1{"과" if relations[0] == "같" else "보다"} {relations[0]}고'
    second = f'Policy 2{"와" if relations[1] == "같" else "보다"} {relations[1]}습니다'
    return f'Policy 3의 총 페널티는 {first}, {second}.'


def render_comparison(frames, selected, env):
    table = case_comparison(frames, selected)
    st.markdown('<div id="ewha-replay-result"></div>', unsafe_allow_html=True)
    st.markdown('### 배정 완료 · 시간과 비용 비교')
    st.caption('문의 1건당 예상 추가 시간과 비용입니다. 공통 본상담 비용은 제외합니다.')
    minimum = table['총 페널티 ($)'].min()
    for col, p in zip(st.columns(3), data.POLICIES):
        r = frames[p].loc[selected]
        best = abs(r.total - minimum) < 1e-12
        with col:
            st.markdown(f'''<div class="case-result{' best' if best else ''}">
<div class="result-name">{data.policy_name(p)}{' · Lowest Penalty' if best else ''}</div>
<div class="policy-description">{POLICY_DESCRIPTIONS[p]}</div>
<div class="result-route">{data.ROUTES[r.route]}</div>
<div class="result-total">${r.total:.4f}</div><div class="result-label">총 페널티 / 문의 1건</div>
<div class="result-detail">고객 추가 지연 <b>{r.delay:g}초</b><br>
직원 추가 업무 <b>{r.staff:g}인·초</b><br>기대 재문의 업무 <b>{r.repeat_staff:g}인·초</b><br>
운영비 <b>${r.operating:.4f}</b><br>리스크 <b>${r.risk:.6f}</b></div></div>''', unsafe_allow_html=True)

    st.markdown('**Policy 3 적용 시 시간·비용 차이**')
    reference = frames['P3'].loc[selected]
    for col, p in zip(st.columns(2), ('P1', 'P2')):
        r = frames[p].loc[selected]
        delay, cost = reference.delay - r.delay, reference.total - r.total
        delay_text = '동일' if abs(delay) < 1e-9 else f'{abs(delay):g}초 {"단축" if delay < 0 else "증가"}'
        cost_text = '동일' if abs(cost) < 1e-12 else f'${abs(cost):.6f} {"낮음" if cost < 0 else "높음"}'
        with col:
            st.markdown(f'**{data.policy_name(p)} 대비**')
            st.write(f'고객 추가 지연: **{delay_text}**')
            st.write(f'총 페널티: **{cost_text}**')
            st.caption(f'운영비 차이 \\${reference.operating-r.operating:+.6f} · 리스크 차이 \\${reference.risk-r.risk:+.6f}')
    st.info(comparison_summary(frames, selected))

    with st.expander('추가 시간·비용의 상세 내역'):
        st.dataframe(table.round(6), hide_index=True, use_container_width=True)
        st.caption('직원 시간은 참여한 직원들의 업무 시간을 합산한 값입니다. 운영비에는 재작업과 예상 재문의 업무가 포함됩니다.')
        direct = data.condition_summary(env).iloc[0].p
        st.caption(f'대분류 연결의 시간·비용·리스크는 직접 처리 {direct:.0%}와 부서 내 전달 {1-direct:.0%}를 반영한 기대값입니다.')
    with st.expander('평가용 정답과 오류 확인'):
        row = frames['P3'].loc[selected]
        st.write(f'정답 의도: **{row.true_intent}** · 정답 부서: **{data.department(row.true_department)}**')
        mapping = {r['intent']: r for r in data.read_json('original_risk_assumptions_and_sources.json')['intent_mapping']}
        grade = mapping[row.true_intent]
        st.write(f"중요도 **{'높음' if grade['importance']=='high' else '낮음'}** · 긴급성 **{'높음' if grade['urgency']=='high' else '낮음'}**")
        if row.true_immediate:
            st.info('정답 기준 즉시 확인 대상입니다.')
        if row.immediate_miss:
            st.warning('이 사례에서는 즉시 확인 표시가 누락되었습니다.')
        st.caption('연결은 모델 예측으로 결정하며, 정답은 결과 평가에 사용합니다.')
    selected_rows = pd.DataFrame([dict(policy=p, case_number=selected+1, **frames[p].loc[selected].to_dict()) for p in data.POLICIES])
    st.download_button('이 문의의 세 정책 결과 CSV 저장', data.csv_bytes(selected_rows),
                       file_name=f'{env}_case_{selected+1:04d}.csv', mime='text/csv', key='download_case')


def render_replay(env, frozen):
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('### 이 문의는 어디로 연결될까요?')
    st.markdown('<div class="demo-instruction">같은 문의를 세 가지 방식으로 배정하고, 걸리는 시간과 비용을 비교합니다.</div>', unsafe_allow_html=True)
    for col, policy in zip(st.columns(3), data.POLICIES):
        with col:
            st.markdown(f'<div class="policy-guide"><div class="guide-name">{data.policy_name(policy)}</div>'
                        f'<div class="guide-title">{POLICY_DESCRIPTIONS[policy]}</div>'
                        f'<p>{POLICY_EXPLANATIONS[policy]}</p></div>', unsafe_allow_html=True)
    with st.expander('중앙 확인과 공통 배정 기준'):
        st.write('중앙 담당자가 문의를 확인하고 상담 내용을 전달한 뒤 전문 담당자에게 연결합니다.')
        st.caption('사기·분실 등의 즉시 확인 규칙은 세 정책에 공통으로 적용합니다.')
    fc, sc = st.columns([1, 1])
    with fc:
        if st.session_state.get('case_group') not in CASE_GROUP_LABELS:
            st.session_state.case_group = next(iter(CASE_GROUP_LABELS))
        group = st.selectbox('사례 유형', list(CASE_GROUP_LABELS), format_func=CASE_GROUP_LABELS.get,
                             key='case_group', on_change=clear_replay)
    with sc:
        query = st.text_input('저장된 문의 검색', placeholder='영어 문장, 정답 의도 또는 문의 번호',
                              key='case_search', on_change=clear_replay)
    catalog = data.filter_cases(env, group, query)
    st.caption(f'검색 결과 {len(catalog):,}건 · {CASE_GROUP_DESCRIPTIONS[group]}')
    if catalog.empty:
        clear_replay()
        st.info('검색 결과가 없습니다. 다른 유형을 선택하거나 검색어를 바꿔 주세요.')
        return
    ids = catalog.row_id.tolist()
    if st.session_state.get('case_id') not in ids:
        st.session_state.case_id = ids[0]
    selected = st.selectbox('문의 선택', ids, key='case_id', on_change=clear_replay,
                            format_func=lambda i: f"#{i+1:04d} · {catalog.loc[i, 'text'][:100]}")
    frames = data.cases(env)
    row = frames['P3'].loc[selected]
    signature = (data.bundle_id(), env, selected)
    if st.session_state.get('replay_completed_for') != signature:
        clear_replay()
    completed = st.session_state.get('replay_completed_for') == signature
    st.markdown(f'<div class="quote">{html.escape(row.text)}</div>', unsafe_allow_html=True)
    st.caption('저장된 BERT 예측과 시뮬레이션 결과를 재생합니다.')
    start_col, speed_col, skip_col = st.columns([1, 1, 1])
    with start_col:
        play = st.button('다시 재생' if completed else '배정 시작', type='primary',
                         use_container_width=True, key='start_replay')
    with speed_col:
        speed = st.selectbox('재생 속도', ['보통', '빠르게'], key='replay_speed', label_visibility='collapsed')
    with skip_col:
        skip = st.button('바로 결과 보기', use_container_width=True, key='skip_replay')
    prediction = st.empty()
    progress = st.empty()
    trail = st.empty()
    stage = st.empty()
    focus = st.empty()

    if not (play or skip or completed):
        trail.markdown(tracker(), unsafe_allow_html=True)
        stage.markdown('<div class="replay-stage waiting">'
                       '<h3>배정 준비 완료</h3><p>배정 시작을 누르면 세 정책의 연결 과정을 차례로 보여줍니다.</p></div>', unsafe_allow_html=True)
        return

    with prediction.container():
        render_prediction(row, frozen)
    if play:
        clear_replay()
        wait = .75 if speed == '보통' else .18
        total_steps = sum(len(data.path_steps(frames[p].loc[selected], env)) for p in data.POLICIES)
        finished = 0
        progress.progress(0, text='예측 확인 완료 · 연결 과정을 시작합니다')
        for index, p in enumerate(data.POLICIES):
            r = frames[p].loc[selected]
            steps = data.path_steps(r, env)
            trail.markdown(tracker(active=index), unsafe_allow_html=True)
            for step_count in range(1, len(steps)+1):
                stage.markdown(policy_card(r, p, env, step_count), unsafe_allow_html=True)
                if index == 0 and step_count == 1:
                    with focus.container():
                        focus_scene('ewha-replay-active')
                finished += 1
                progress.progress(finished/total_steps, text=f'{data.policy_name(p)} · {steps[step_count-1]}')
                time.sleep(wait)
            stage.markdown(policy_card(r, p, env, len(steps), complete=True), unsafe_allow_html=True)
            time.sleep(wait)
    st.session_state.replay_completed_for = signature
    if play or skip:
        # Refresh button labels and persist the completed view after the one-shot action.
        st.session_state.replay_focus_result = True
        st.rerun()
    progress.progress(1.0, text='세 정책의 배정 과정이 완료되었습니다')
    trail.markdown(tracker(complete=True), unsafe_allow_html=True)
    # Clear the animated stage before rendering its final, persistent comparison.
    stage.empty()
    render_comparison(frames, selected, env)
    if st.session_state.pop('replay_focus_result', False):
        with focus.container():
            focus_scene('ewha-replay-result')
    with st.expander('세 정책의 연결 과정 다시 살펴보기', expanded=False):
        for col, p in zip(st.columns(3), data.POLICIES):
            r = frames[p].loc[selected]
            with col:
                st.markdown(policy_card(r, p, env, len(data.path_steps(r, env)), complete=True), unsafe_allow_html=True)
