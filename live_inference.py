"""Local inference with the verified original BERT and frozen routing rules."""
from functools import lru_cache
from pathlib import Path
import hashlib
import importlib.util
import json
import os
import re
import sys
import time

import numpy as np
import data_access as data

MODEL_DIR = data.ROOT / 'models' / 'original_bert'
VERIFICATION = data.ROOT / 'data' / 'live_model_verification.json'
MAX_LENGTH = 64


def verification():
    if not VERIFICATION.is_file():
        raise RuntimeError('원래 BERT 모델의 일치 검증이 아직 완료되지 않았습니다.')
    report = json.loads(VERIFICATION.read_text(encoding='utf-8'))
    if report.get('status') != 'verified':
        raise RuntimeError('검증을 통과한 원래 BERT 모델이 필요합니다.')
    return report


def validate_text(text):
    text = str(text).strip()
    if not text:
        raise ValueError('배정할 영어 은행 문의를 입력해 주세요.')
    if len(text) > 1000:
        raise ValueError('문의가 너무 깁니다. 핵심 내용을 1~2문장으로 줄여 주세요.')
    if not re.search('[A-Za-z]', text):
        raise ValueError('이 모델은 영어 문의용입니다. 영어로 문의를 입력해 주세요.')
    if re.search('[가-힣ㄱ-ㅎㅏ-ㅣ]', text):
        raise ValueError('이 모델은 영어 문의로 학습했습니다. 문의를 영어로 바꿔 주세요.')
    return text


@lru_cache(maxsize=1)
def load_model():
    report = verification()
    expected = report.get('model_files_sha256', {})
    if 'model.safetensors' not in expected or 'config.json' not in expected:
        raise RuntimeError('모델 무결성 기록이 없습니다.')
    for name, checksum in expected.items():
        if Path(name).name != name:
            raise RuntimeError('잘못된 모델 파일 경로입니다.')
        path = MODEL_DIR / name
        if not path.is_file():
            raise RuntimeError('원래 BERT 모델 폴더가 없습니다. 실행 ZIP을 전체 압축 해제해 주세요.')
        with path.open('rb') as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
            actual = digest.hexdigest()
        if actual != checksum:
            raise RuntimeError(f'검증된 파일과 다릅니다: {name}')
    # Reuse this workspace's already-installed Hugging Face packages, when present.
    # Portable installations use requirements_live.txt instead.
    vendor = data.ROOT.parents[1] / 'tmp' / 'banking77_pydeps'
    if importlib.util.find_spec('transformers') is None and (vendor/'transformers').is_dir():
        sys.path.insert(0, str(vendor))
    os.environ['USE_TF'] = '0'
    os.environ['USE_FLAX'] = '0'
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError as exc:
        raise RuntimeError('새 문의 입력용 패키지가 필요합니다. requirements_live.txt를 설치해 주세요.') from exc
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR, local_files_only=True, trust_remote_code=False)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_DIR, local_files_only=True, use_safetensors=True, trust_remote_code=False,
    ).to('cpu').eval()
    labels = [model.config.id2label[i] for i in range(model.config.num_labels)]
    mapping = data.read_json('department_mapping.json')['intent_to_department']
    if model.config.model_type != 'bert' or len(labels) != 77 or set(labels) != set(mapping):
        raise RuntimeError('77개 의도 및 대분류 매핑이 모델과 일치하지 않습니다.')
    return tokenizer, model, labels


def route_probabilities(probabilities, labels, env):
    """No ground truth or cost calculation: inference probabilities → routes only."""
    probabilities = np.asarray(probabilities, dtype=np.float64)
    mapping = data.read_json('department_mapping.json')['intent_to_department']
    if probabilities.shape != (77,) or len(labels) != 77 or set(labels) != set(mapping):
        raise ValueError('77개 의도 확률과 라벨 매핑이 필요합니다.')
    if not np.isfinite(probabilities).all() or (probabilities < 0).any() or not np.isclose(probabilities.sum(), 1):
        raise ValueError('유효하지 않은 확률입니다.')
    frozen = data.read_json('frozen_thresholds.json')
    thresholds = frozen['selected'][env]
    guard = frozen['common_guard']
    immediate = set(guard['immediate_intents'])
    index = int(np.argmax(probabilities))
    intent = labels[index]
    fine_confidence = float(probabilities[index])
    category_probs = np.zeros(len(data.DEPARTMENTS), dtype=np.float64)
    for name, probability in zip(labels, probabilities):
        category_probs[int(mapping[name])] += probability
    category = int(np.argmax(category_probs))
    cat_confidence = float(category_probs[category])
    immediate_score = float(sum(probabilities[i] for i, name in enumerate(labels) if name in immediate))
    top_immediate = intent in immediate
    guard_flag = not top_immediate and immediate_score >= guard['selected_urgent_score_threshold']
    policies = []
    for policy in data.POLICIES:
        tf, tc = thresholds[policy]['tf'], thresholds[policy]['tc']
        route = 'fine'
        if policy != 'P1' and fine_confidence < tf:
            route = 'department' if policy == 'P3' and cat_confidence >= tc else 'central'
        if guard_flag:
            route = 'central'
        destination = (int(mapping[intent]) if route == 'fine' else category) if route != 'central' else None
        if guard_flag:
            reason = f"즉시 확인 의도 확률 합 {immediate_score:.1%}가 공통 기준 {guard['selected_urgent_score_threshold']:.1%} 이상입니다."
        elif policy == 'P1':
            reason = '가장 높은 확률의 세부 의도 담당자에게 연결합니다.'
        elif route == 'fine':
            reason = f'세부 확신도 {fine_confidence:.1%} ≥ 기준 {tf:.1%}'
        elif route == 'department':
            reason = f'세부 확신도 {fine_confidence:.1%} < {tf:.1%}, 대분류 확신도 {cat_confidence:.1%} ≥ {tc:.1%}'
        else:
            reason = (f'세부 확신도 {fine_confidence:.1%} < 기준 {tf:.1%}' if policy == 'P2' else
                      f'세부 확신도 {fine_confidence:.1%} < {tf:.1%}, 대분류 확신도 {cat_confidence:.1%} < {tc:.1%}')
        policies.append({'policy': policy, 'route': route, 'department_id': destination,
                         'reason': reason, 'tf': tf, 'tc': tc,
                         'priority': bool(guard_flag or top_immediate)})
    return {'predicted_intent': intent, 'predicted_fine_department': int(mapping[intent]),
            'fine_confidence': fine_confidence, 'predicted_department': category,
            'department_confidence': cat_confidence, 'immediate_score': immediate_score,
            'guard_flag': bool(guard_flag), 'top_immediate': bool(top_immediate),
            'policies': policies, 'top_intents': [
                {'intent': labels[i], 'probability': float(probabilities[i])}
                for i in np.argsort(-probabilities, kind='stable')[:3]],
            'temperature': frozen['temperature_from_previous_validation']}


def predict_text(text, env):
    text = validate_text(text)
    tokenizer, model, labels = load_model()
    import torch
    # Never silently discard the end of a customer's new inquiry.
    tokens = tokenizer(text, add_special_tokens=True, truncation=False)
    if len(tokens['input_ids']) > MAX_LENGTH:
        raise ValueError(f"문의가 모델 입력 길이를 넘습니다 ({len(tokens['input_ids'])}/{MAX_LENGTH} 토큰). 핵심 내용을 더 짧게 작성해 주세요.")
    inputs = tokenizer(text, truncation=True, max_length=MAX_LENGTH, padding=True, return_tensors='pt')
    started = time.perf_counter()
    with torch.inference_mode():
        logits = model(**inputs).logits[0].cpu().numpy().astype(np.float64)
    temperature = data.read_json('frozen_thresholds.json')['temperature_from_previous_validation']
    scaled = logits/temperature
    weights = np.exp(scaled-scaled.max())
    result = route_probabilities(weights/weights.sum(), labels, env)
    result.update(text=text, environment=env, token_count=len(tokens['input_ids']),
                  inference_seconds=time.perf_counter()-started,
                  result_bundle_id=data.bundle_id(),
                  model='original_bert_20261125_191526', ground_truth_known=False)
    return result
