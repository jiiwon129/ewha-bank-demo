"""Read-only replay of the final frozen BERT routing evaluation."""
from pathlib import Path
from functools import lru_cache
import hashlib
import io
import json
import re
import zipfile
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / 'data' / 'saved_results.zip'
PRIMARY = 'warm_standard_p0.8000_rework30'
POLICIES = ('P1', 'P2', 'P3')
POLICY_NAMES = {'P1': 'Policy 1', 'P2': 'Policy 2', 'P3': 'Policy 3'}
ROUTES = {'fine': '세부 연결', 'department': '대분류 연결', 'central': '중앙 검토'}
DEPARTMENTS = {
    0: '카드 발급·관리', 1: '카드 결제·환불', 2: '계좌 이체·송금',
    3: '충전·잔액 관리', 4: '사기·분실·보안', 5: 'ATM·현금 서비스',
    6: '외환·다중통화', 7: '본인 확인·인증', 8: '계정·개인정보 관리',
}
FILTERS = ('P3 개선 사례', 'P3 악화 사례', '세 정책의 동일 처리',
           'P3 대분류 연결', '즉시 확인 대상', '즉시 확인 누락', '전체 문의', '즉시 확인 비대상',
           'P3 단독 최저 사례', '다른 정책 우위 사례')
_active_bundle_fingerprint = None


def refresh_bundle():
    """Invalidate cached data after a complete on-disk results bundle update."""
    global _active_bundle_fingerprint
    paths = (ARCHIVE, ROOT/'data'/'manifest.json')
    fingerprint = tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in paths)
    if fingerprint != _active_bundle_fingerprint:
        for reader in (manifest, verify_files, read_json, summary, cases, statistics):
            reader.cache_clear()
        _active_bundle_fingerprint = fingerprint
    return fingerprint


def bundle_id():
    return manifest()['source_sha256']

def policy_name(policy):
    return POLICY_NAMES[policy]

def policy_text(text):
    return re.sub(r'P([123])', r'Policy \1', text)

@lru_cache(maxsize=1)
def manifest():
    return json.loads((ROOT/'data'/'manifest.json').read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def verify_files():
    for rel, expected in manifest()['files_sha256'].items():
        path=ROOT/rel
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError(f'결과 파일이 변경되었습니다: {rel}')
    return True

@lru_cache(maxsize=16)
def read_json(name):
    with zipfile.ZipFile(ARCHIVE) as z:
        return json.loads(z.read(name))

@lru_cache(maxsize=1)
def summary():
    with zipfile.ZipFile(ARCHIVE) as z:
        df=pd.read_csv(io.BytesIO(z.read('main_A_comparison.csv')))
    groups = df.groupby('environment').policy.agg(list)
    if not len(groups) or not all(sorted(policies)==sorted(POLICIES) for policies in groups):
        raise ValueError('각 운영조건에 세 정책의 최종 결과가 필요합니다.')
    return df

def environment(mode='warm', direct=80, rework=30):
    if mode not in ('warm','simple') or direct not in (60,80) or rework not in (0,15,30,60):
        raise ValueError('저장된 운영조건만 선택할 수 있습니다.')
    return f'{mode}_standard_p{direct/100:.4f}_rework{rework}'

def condition_summary(env):
    return summary().loc[summary().environment.eq(env)].set_index('policy').loc[list(POLICIES)].copy()


def operating_efficiency(env):
    """Aggregate recorded routes and workload without changing their costs."""
    records = []
    for policy, frame in cases(env).items():
        n = len(frame)
        central = int(frame.route.eq('central').sum())
        records.append({
            'policy': policy, 'n': n, 'automatic_count': n-central,
            'central_count': central, 'wrong_department_count': int(frame.wrong.sum()),
            'automatic_rate': (n-central)/n, 'central_rate': central/n,
            'wrong_department_rate': float(frame.wrong.mean()),
            'staff_seconds_per_inquiry': float(frame.staff.mean()),
            'repeat_staff_seconds_per_inquiry': float(frame.repeat_staff.mean()),
            'total_staff_minutes_per_1000': float((frame.staff+frame.repeat_staff).mean()*1000/60),
            'customer_delay_seconds_per_inquiry': float(frame.delay.mean()),
        })
    return pd.DataFrame(records).set_index('policy').loc[list(POLICIES)]

@lru_cache(maxsize=4)
def cases(env):
    if env not in summary().environment.values:
        raise ValueError('Unknown environment')
    result={}
    with zipfile.ZipFile(ARCHIVE) as z:
        for p in POLICIES:
            df=pd.read_csv(io.BytesIO(z.read(f'test_rows_{env}_{p}_A.csv')))
            if len(df)!=3080: raise ValueError('Test 문의 수 불일치')
            for col in ('guard_flag','true_immediate','same_department_fine_error','wrong',
                        'confirm','immediate_miss','priority_miss'):
                if df[col].dtype!=bool:
                    converted=df[col].astype(str).str.lower().map({'true':True,'false':False,'1':True,'0':False})
                    if converted.isna().any(): raise ValueError(f'Invalid flag: {col}')
                    df[col]=converted.astype(bool)
            result[p]=df
    keys=['text','true_intent','predicted_intent']
    if not all(result['P1'][keys].equals(result[p][keys]) for p in POLICIES):
        raise ValueError('문의 순서가 서로 다릅니다.')
    return result

def case_catalog(env):
    rows=cases(env)
    df=rows['P3'][['text','true_intent','predicted_intent','guard_flag','true_immediate']].copy()
    df['row_id']=df.index
    for p in POLICIES:
        df[f'route_{p}']=rows[p].route
        df[f'total_{p}']=rows[p].total
        df[f'miss_{p}']=rows[p].immediate_miss
    df['delta']=df.total_P3-df.total_P2
    return df

def filter_cases(env, group, query=''):
    df=case_catalog(env)
    masks={
        FILTERS[0]:df.delta < -1e-12,
        FILTERS[1]:df.delta > 1e-12,
        FILTERS[2]:(df.route_P1==df.route_P2)&(df.route_P2==df.route_P3)&
                   (abs(df.total_P1-df.total_P3)<1e-12)&(abs(df.delta)<1e-12),
        FILTERS[3]:df.route_P3.eq('department'), FILTERS[4]:df.true_immediate,
        FILTERS[5]:df[['miss_P1','miss_P2','miss_P3']].any(axis=1),
        FILTERS[6]:pd.Series(True,index=df.index),
        FILTERS[7]:~df.true_immediate,
        'P3 단독 최저 사례': (df.total_P3 < df.total_P1-1e-12) & (df.total_P3 < df.total_P2-1e-12),
        '다른 정책 우위 사례': (df.total_P3 > df.total_P1+1e-12) | (df.total_P3 > df.total_P2+1e-12),
    }
    df=df.loc[masks[group]]
    if query.strip():
        q=query.strip()
        mask=df.text.str.contains(q,case=False,regex=False)|df.true_intent.str.contains(q,case=False,regex=False)
        if q.isdigit(): mask|=df.row_id.eq(int(q)-1)
        df=df.loc[mask]
    # Preserve source ordering; do not choose cases by largest benefit.
    return df.sort_index()

def department(value):
    try: return DEPARTMENTS.get(int(value),str(value))
    except (ValueError,TypeError): return str(value)

def threshold_rows(env):
    selected=read_json('frozen_thresholds.json')['selected'][env]
    return pd.DataFrame([{
        '정책':policy_name(p), '세부 의도 기준':selected[p]['tf'],
        '대분류 기준':selected[p]['tc'] if p=='P3' else np.nan,
        'Validation 총 페널티 ($/1,000건)':selected[p]['validation']['total_usd_per_1000'],
    } for p in POLICIES])

def route_reason(row, policy, env):
    chosen=read_json('frozen_thresholds.json')['selected'][env][policy]
    immediate=read_json('frozen_thresholds.json')['common_guard']['immediate_intents']
    if row.guard_flag:
        return '즉시 확인 의도들의 확률 합이 공통 기준을 충족하여 중앙 우선 검토로 연결합니다.'
    if row.route=='fine':
        reason=('가장 가능성이 높은 세부 의도의 담당자에게 연결합니다.' if policy=='P1' else
                f"세부 의도 확신도 {row.fine_confidence:.1%}가 기준 {chosen['tf']:.1%} 이상입니다.")
    elif row.route=='department':
        reason=(f"세부 확신도 {row.fine_confidence:.1%}는 {chosen['tf']:.1%} 미만이고, "
                f"대분류 확신도 {row.department_confidence:.1%}는 {chosen['tc']:.1%} 이상입니다.")
    else:
        reason='자동 연결의 확신도 기준에 도달하지 않아 중앙 담당자가 배정을 확인합니다.'
    if row.predicted_intent in immediate:
        reason+=' 예측 의도가 사기·도난 등 즉시 확인 대상이므로 우선 확인 표시를 유지합니다.'
    return reason

def path_steps(row, env):
    e=condition_summary(env).iloc[0]
    if row.route=='central':
        return ['문의 접수','중앙 우선 확인' if row.guard_flag else '중앙 배정 확인', '적절한 전문 담당자에게 연결']
    steps=['문의 접수', (f'세부 담당: {row.predicted_intent}' if row.route=='fine'
                       else f'부서: {department(row.evaluated_routed_department)}')]
    if row.wrong:
        steps+=['부서 오배정 확인','중앙으로 복귀·재배정',f'정답 부서: {department(row.true_department)}']
    elif row.same_department_fine_error:
        steps += [f"같은 부서의 세부 오류 · 재작업 {e.rework_seconds:g}초",'추가 확인 25초',
                  f"직접 처리 {e.p:.0%} / 부서 내 전달 {1-e.p:.0%}"]
    elif row.route=='department':
        steps += ['추가 확인 25초',f"직접 처리 {e.p:.0%} / 부서 내 전달 {1-e.p:.0%}"]
    else:
        steps+=['정확한 세부 담당자에게 연결']
    return steps

@lru_cache(maxsize=1)
def statistics():
    return pd.read_csv(ROOT/'data'/'P3_below_both_joint_Holm16.csv')

def paired_statistics(env):
    frame=pd.read_csv(ROOT/'data'/'all_pairwise_tests_Holm32.csv')
    return frame.loc[frame.environment.eq(env)].copy()

def csv_bytes(df):
    return df.to_csv(index=False).encode('utf-8-sig')
