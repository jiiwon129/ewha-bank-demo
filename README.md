# 이화은행 문의 배정 데모

최종 선정 BERT로 새 영어 문의를 배정하고, 저장된 사례의 Policy 1·2·3 연결 과정을 재생합니다.
수업 프로젝트를 위한 가상 은행이며 실제 금융 서비스를 제공하지 않습니다.

## Streamlit Community Cloud

- Entry point: `app.py`
- Python: **3.11**
- 별도 API 키 및 유료 추론 서비스 불필요
- 모델과 저장 결과는 `v1.0.0` Release의 `ewha-demo-assets-v1.part001` ~ `part020` 분할 파일에 보관
- 최초 실행 시 자산을 내려받아 SHA-256 검증 후 사용

확정된 BERT 가중치, Validation 임계값 및 계산식은 원본과 동일합니다.
공개 배포본에서는 메타데이터에 있던 로컬 컴퓨터 경로만 제거했습니다.
사용자 입력은 별도 파일이나 데이터베이스에 저장하지 않습니다.

## 로컬 실행

```bash
pip install -r requirements.txt
streamlit run app.py
```

데이터: BANKING77 (PolyAI). BERT 계열 모델 기반.
학교 심벌 출처는 배포 자산의 `assets/SOURCE.txt`에 기록되어 있습니다.
