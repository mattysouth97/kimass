# Claude Code Prompt — 제안서 출력 품질 업그레이드 (Gold Standard 적용)

> **상태: 계획된 로드맵 (미구현).** 이 문서는 RFP→제안서 파이프라인의 출력 품질을
> 한국 공공 제안서 수준으로 끌어올리기 위한 목표 사양이다. 현재 파이프라인은 아직
> `[src: ...]` 인용 토큰을 노출하고, 아래의 정식 문서 구조를 갖추지 않았다.
> 제안서 생성·포매팅 작업(`compose_hwpx_draft`, `services/propose_pipeline.py`,
> `services/pdf_writer.py`, `services/hwpx_runner.py`, 번들 `skills/propose/`)을
> 변경하기 전에 이 문서를 참조할 것.
>
> **출처:** 업로드된 스펙 `claude_code_prompt_proposal_quality_upgrade.md` (faithful copy).
> §7의 골드 스탠다드 PDF는 이 저장소에 포함되어 있지 않다 — 별도로 확보해야 함.

## 0. Context

현재 제안서 생성 파이프라인은 다음 문제로 한국 공공 RFP 응답 수준에 미달함:

1. 최종 출력물에 인용 토큰(`[src: deck#slide-12]`, `[src: intake]`, `[src: reference#p-34]`)이 **그대로 노출**됨 → 발주처(공공기관) 평가위원이 볼 수 없는 내부 메타정보
2. 본문 내 `(TBD — 분석가 확인 필요)` 마커가 발주처 제출본에까지 남아 있음
3. 정식 제안서 구조(표지 → 제출문 → 목차 → Chapter 1/2/3) 부재
4. 한국 공공 제안서의 정형화된 표·조직도·간트차트 블록(`업체 일반사항`, `투입인력 이력사항`, `유사용역 수행실적`, `과업 수행조직도`, `용역수행 일정`)이 누락되거나 빈약함
5. Bullet 위계(`n → Ÿ → -`), 페이지 번호(`- N -`), 챕터 디바이더가 한국 공공문서 관례와 불일치

**Gold Standard 참조**: `지속가능발전경영센터(주)`가 `한국에너지공단`에 제출한 `산업발전부문 목표관리제 중장기 발전방향 연구` 제안서 (총 68p, 7개월 용역, 29인 투입).

---

## 1. 목표

기존 생성 파이프라인을 리팩터링하여 **발주처 평가위원이 즉시 제출 가능한 수준의 한국 공공 제안서**를 산출한다. 인용 검증 시스템은 내부 트래킹용으로 유지하되, 최종 산출물에는 노출시키지 않는다.

---

## 2. Required Changes

### 2.1 인용 토큰 처리 (Critical)

**기존 동작**:
```
"LoRaWAN 기반 센서 네트워크를 통해 실시간 모니터링 구현 [src: deck#slide-12].
센서 수량은 (현장 조사 후 확정 예정 · TBD — 분석가 확인 필요) [src: intake]이며..."
```

**개선 동작**: 인용 메타데이터는 별도 사이드카(side-car) 파일로 분리.

- `draft_internal.md` — 인용 토큰 포함 (린터·분석가 검토용, 내부)
- `proposal_final.md` — 인용 토큰 완전 제거, TBD는 한국어 자연 표현으로 변환 (발주처 제출용)

**TBD 변환 규칙**:
| 내부 표현 | 외부 표현 (제안서 본문) |
|---|---|
| `(현장 조사 후 확정 예정 · TBD)` | "현장 실사 결과를 반영하여 최종 산정 예정" |
| `(SCADA 제조사/버전 확정 후 보완 · TBD)` | "기존 시스템 사양 확인 후 세부 연동방안 확정" |
| `(단가 협의 필요 · TBD)` | "발주처 협의를 통해 결정" |

P0 TBD 항목이 미해결인 경우 → 빌드 실패(`exit 1`), 제출 차단.

```python
# scripts/export_final.py 신규 작성
def strip_citation_tokens(md: str) -> str:
    """[src: ...] 토큰을 모두 제거하고, TBD 마커를 한국어 자연 표현으로 치환"""
    
def assert_no_p0_tbd(md: str) -> None:
    """P0 분류된 TBD가 남아있으면 RuntimeError raise"""
```

---

### 2.2 정식 제안서 구조 (필수 골격)

`proposal_final.docx`는 다음 구조를 **반드시** 따른다:

```
[표지 페이지]
  - 발주처 로고 (한국에너지공단 등)
  - 두 줄짜리 가로 라인 사이에 용역명 (예: "산업발전부문 목표관리제 중장기 발전방향 연구")
  - [ 제 안 서 ] (자간 넓힘)
  - 수행기관: 더키(주) (또는 해당 기관)

[제안서 제출문 — 1p]
  - 표 형식: 용역명 / 수행자(대표기관) / 사업관리자(PM) / 사업기간 / 참여인력 / 실무담당자
  - 끝맺음: "귀 공단의 용역사업 공고 및 관리규정에 따라 상기 용역사업을 성실히 수행코자 제안서를 제출합니다."
  - 제출일자, 사업관리자 (인), 신청기관장 (직인)
  - "[발주처] 이사장 귀하"

[목차]

[Chapter 01] 업체 일반사항
  1. 일반현황 (표)
  2. 경영상태, 조직 및 인원현황 (재정상태 표 + 조직도)
  3. 인력 투입 및 배치 (요약 표 + 개인별 이력 카드)
  4. 유사용역 수행실적 (최근 3년, 표)

[Chapter 02] 용역수행계획
  1. 용역수행 방법 (배경·필요성, 목적·내용·범위)
  2. 용역수행 능력
  3. 용역수행 일정 및 수행내용 (간트 차트)
  4. 기타

[Chapter 03] 용역추진전략 (전체 분량의 50% 이상)
  - 과업별 세부 전략, 추진방법, 예시 표·그림
```

**Chapter 디바이더 페이지**: 각 챕터 시작 전에 별도 디바이더 페이지 삽입.
```
Chapter 01

업체 일반사항

[용역명을 하단에 작게 표기]
```

---

### 2.3 필수 콘텐츠 블록 (Templates)

#### 2.3.1 일반현황 표
```
| 회 사 명 | ... | 대 표 자 | ... |
| 사 업 분 야 | ... |
| 주    소 | ... |
| 전 화 번 호 | 전화 / 팩스 |
| 회사 설립 년도 | ... |
| 해당부문 종사기간 | YYYY.MM ~ YYYY.MM (만 N년) |
| 주 요 연 혁 | (연도별 bullet) |
```

#### 2.3.2 경영상태 표 (최근 3개년)
```
                              (단위: 백만원)
| 구  분 | YYYY년 | YYYY년 | YYYY년 |
| 매출액 | ... |
| 당기순이익 | ... |
| 총 자산 | ... |
| 총 부채 | ... |
| 총 자본금 | ... |
```

#### 2.3.3 조직도 (SVG/이미지)
- 트리 구조, 상단 대표이사 → 사내이사 → 본부 → 팀
- 본 용역 참여 부서는 음영 또는 굵은 테두리로 강조
- 색상: 네이비 #1F3A5F, 보조 #4A6FA5 (공공기관 정서 부합)

#### 2.3.4 투입인력 요약 표
```
| 구분 | 성명(연령) | 참여기간(개월) | 기술등급 | 본사업참여직위 | 자격증명 | 유사분야참여실적(년) |
```

#### 2.3.5 투입인력 개인별 이력 카드 (1인 1블록)
```
| 성 명 | ... | 소 속 | ... | 직 책 | ... |
| 연 령 | 만 N세 | 해당분야근무경력(년) | N년 |
| 본과업 참여임무 | ... | 자 격 증 | ... |
| 본사업 참여기간 | N개월 | 참 여 율 | 20% |

경력사항
| 사 업 명 | 참여기간 | 담당업무 | 발주처 | 비고 |
| ... |
```

#### 2.3.6 유사용역 수행실적 표 (최근 3년)
```
                              (단위: 천원)
| 계약명 | 계약기간 | 계약금액 | 발주처 | 비고 |
```

#### 2.3.7 과업 수행조직도
- 총괄책임자(PM) 상단 박스
- 좌측 전문위원(외부 자문) 박스, 우측에 본 용역 4~5개 task force 박스
- 각 task force: `<책임자>` / `<실무책임자>` / 참여인력 N인

#### 2.3.8 용역수행 일정 (간트차트)
```
| 과업내용 | 1개월 | 2개월 | 3개월 | 4개월 | 5개월 | 6개월 | 7개월 |
| 1. ... | ███ |
| 2. ... |     | ███ | ███ |
```
- 단계별 색상 통일 (네이비 계열, 채도 다르게)
- 정기보고/수시보고 하단 별도 표시

---

### 2.4 Bullet 위계 및 포맷 규칙

**한국 공공문서 정형 위계** (Gold Standard 그대로 사용):
```
n   (1단계, 굵게, 검정 사각형 마커)
Ÿ   (2단계, 작은 동그라미)
-   (3단계, 하이픈)
ㆍ  또는 *   (4단계, 부연 설명용)
```

- 마크다운 `#`, `##`, `###` 헤더 → 한국 공공문서 위계로 변환
- 마크다운 `-`, `*` → `n` / `Ÿ` / `-`로 위계 매핑
- 한글 폰트: **맑은 고딕 (Malgun Gothic)**, 본문 10pt, 헤더 12~14pt
- 영문/숫자 폰트: 한글과 동일 (혼용 시 자간 보정)
- 줄간격: 1.5

---

### 2.5 색상·디자인 가이드

| 용도 | HEX |
|---|---|
| Primary (제목 라인, 챕터 헤더) | `#1F3A5F` (Navy) |
| Secondary (조직도 박스, 표 헤더 배경) | `#4A6FA5` (Steel Blue) |
| Accent (간트차트 진행구간) | `#F5A55D` (Warm Orange, 채도 낮춤) |
| Table Border | `#B0B7BF` |
| 본문 텍스트 | `#1A1A1A` |

**금지**:
- 무지개색, 형광색, 그라데이션 과다 사용
- 이모지 (📊, ✅ 등) 본문 사용
- 산세리프 외 폰트 (Comic Sans 등)
- 의미 없는 아이콘 장식

---

### 2.6 페이지 번호 및 헤더/푸터

- 본문 페이지 하단 중앙: `- N -` 형식 (Gold Standard와 동일)
- 표지·디바이더 페이지에는 페이지 번호 표시 안 함
- 푸터 좌측: 용역명 (작게, 회색)
- 푸터 우측: 수행기관명 (작게, 회색)

---

## 3. 파이프라인 개편안

### 3.1 신규/수정 스크립트

```
scripts/
├── citation_lint.py          (기존, 유지)
├── source_diversity.py        (기존, 유지)
├── export_internal.py         (신규) — 인용 토큰 포함 draft_internal.md 생성
├── export_final_md.py         (신규) — 토큰 제거 + TBD 변환 → proposal_final.md
├── export_docx.py             (수정) — proposal_final.md를 docx 골격에 주입
├── render_org_chart.py        (신규) — 조직도 SVG 자동 생성
├── render_gantt.py            (신규) — 용역수행 일정 간트차트 SVG 생성
└── build_proposal.py          (신규, 오케스트레이터)
```

### 3.2 빌드 플로우

```bash
# 1. 내부 검증 (인용·다양성·TBD 우선순위)
python scripts/citation_lint.py draft_internal.md
python scripts/source_diversity.py draft_internal.md
python scripts/check_tbd_priority.py draft_internal.md  # P0 미해결 시 차단

# 2. 발주처 제출본 생성
python scripts/export_final_md.py draft_internal.md proposal_final.md

# 3. 표·차트 자동 렌더
python scripts/render_org_chart.py config/org.yaml assets/org_chart.svg
python scripts/render_gantt.py config/schedule.yaml assets/gantt.svg

# 4. DOCX 빌드 (docx npm library 또는 python-docx)
python scripts/export_docx.py proposal_final.md proposal_final.docx \
  --template templates/korean_public_rfp.docx \
  --org-chart assets/org_chart.svg \
  --gantt assets/gantt.svg

# 5. PDF 변환 (LibreOffice headless)
soffice --headless --convert-to pdf proposal_final.docx

# 6. QA: 1페이지씩 PNG로 변환해 시각 검수
pdftoppm proposal_final.pdf qa/page -png -r 150
```

### 3.3 템플릿 파일

```
templates/
├── korean_public_rfp.docx     — 표지·제출문·목차·챕터 디바이더 마스터
├── personnel_card.md          — 개인별 이력 카드 마크다운 템플릿
├── similar_projects_table.md  — 유사용역 실적 표 템플릿
└── styles.yaml                — 폰트·색상·여백 설정
```

---

## 4. 수용 기준 (Definition of Done)

생성된 `proposal_final.pdf`가 다음을 **모두** 충족해야 함:

- [ ] 본문 전체에서 `[src: ...]` 토큰 검색 결과 0건 (`grep -c '\[src:' = 0`)
- [ ] `TBD` 문자열 검색 결과 0건
- [ ] 표지 + 제출문 + 목차 + Chapter 01/02/03 디바이더 페이지 모두 존재
- [ ] 개인별 이력 카드가 투입인력 N명 전원에 대해 생성됨
- [ ] 조직도·과업 수행조직도·간트차트 3종이 모두 임베드됨
- [ ] 모든 본문 페이지 하단에 `- N -` 형식 페이지 번호
- [ ] 한글 폰트가 맑은 고딕으로 통일 (다른 폰트 혼입 시 빌드 경고)
- [ ] 컬러 팔레트가 §2.5에 정의된 5색 외 사용 없음
- [ ] Chapter 03(용역추진전략)이 전체 분량의 50% 이상
- [ ] Gold Standard PDF와 시각적 검수(`qa/page-*.png`) 비교 시 레이아웃 위계가 일치

---

## 5. 작업 우선순위

| Priority | 작업 | 예상 소요 |
|---|---|---|
| P0 | 인용 토큰 제거 파이프라인 (`export_final_md.py`) | 0.5d |
| P0 | DOCX 템플릿 마스터 (`korean_public_rfp.docx`) | 1.0d |
| P0 | TBD 우선순위 빌드 게이트 | 0.5d |
| P1 | 표지·제출문·디바이더 자동 생성 | 1.0d |
| P1 | 개인별 이력 카드 렌더러 | 0.5d |
| P1 | 조직도·과업 수행조직도 SVG 렌더러 | 1.0d |
| P1 | 간트차트 SVG 렌더러 | 0.5d |
| P2 | 폰트·색상·여백 styles.yaml | 0.5d |
| P2 | QA 자동화 (페이지별 PNG diff) | 0.5d |

**총 예상 소요**: 6.0 man-days

---

## 6. 주의사항

1. **인용 검증 시스템 자체는 제거하지 말 것**. 내부 품질 관리에 여전히 필요함. 외부 노출만 차단.
2. 개인정보(투입인력 생년월일, 휴대전화)는 제출문·이력 카드에만 표시하고 본문에는 표시하지 않음.
3. 발주처별로 표지 로고·"○○ 이사장 귀하" 문구가 달라지므로 `config/client.yaml`로 변수화.
4. 한국 공공 제안서 평가는 **가독성·정형성·신뢰감**이 핵심. 화려한 디자인보다 골드 스탠다드 위계를 정확히 따르는 것이 가산점.
5. 표·그림 캡션은 `< 표 제목 >` 형식 (Gold Standard 관례).

---

## 7. Reference Asset

골드 스탠다드 파일: `/mnt/user-data/uploads/_제안서__산업발전부문_목표관리제_중장기_발전방향_연구_최종.pdf`

리팩터링 작업 시 이 PDF를 페이지별 PNG로 추출하여(`pdftoppm gold_standard.pdf gold/page -png -r 150`) 시각 레퍼런스로 항상 참조할 것.
