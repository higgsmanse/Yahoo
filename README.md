# Yahoo! 뉴스 일본어 MP3 & 학습 노트 자동 생성기

Yahoo! 뉴스 재팬의 카테고리별 주요 기사를 매일 자동으로 수집해 일본어 음성 파일(MP3)과 시사 어휘·한국어 번역 학습 문서(DOCX, MD)를 생성하고 GitHub Releases에 배포하는 저장소입니다.

## 주요 기능 및 기준

- **기사 수집 (`fetch_news.py`)**
  - 대상 피드: `国内`(국내), `国際`(국제), `地域`(지역) RSS에서 카테고리별 첫 번째 조건 충족 기사 1건씩 수집
  - 본문 기준: 줄바꿈을 제외한 순수 본문 **500자 이상**이며 말줄임표(`…`, `...`)로 잘리지 않은 기사만 채택
  - 노이즈 제거: 기자 바이라인, 언론사 크레딧, 사진·영상 안내 문구, 인용 소제목 필터링
- **음성 합성 (`make_mp3.py`)**
  - `edge-tts` (`ja-JP-NanamiNeural`)로 기사별 음성을 생성하고 하나의 MP3로 병합
  - 각 기사의 시작 타임스탬프(`MM:SS` 또는 `HH:MM:SS`)를 `mp3_meta.json`에 기록
- **어휘 추출 및 번역 (`make_doc.py`)**
  - Gemini API (`gemini-3.5-flash-lite`, 폴백 `gemini-3.8-flash`)로 JSON 형식의 어휘 목록과 문단별 한국어 번역 생성
  - 어휘 개수: 기사당 **최소 40개 ~ 최대 50개** (40개 미만이면 기선정 어휘를 제외하고 최대 3회 자동 추가 요청)
  - 선정 우선순위: **관용어 → JLPT 1급 이상 → JLPT 1급(N1) → JLPT 2급(N2)**
  - 제외 기준: JLPT 3급(N3) 이하 기초·일상 어휘 제외, 같은 기사 및 다른 기사 간 중복 어휘 제거

## 실행 일정 및 산출물

- **자동 실행**: 매일 `23:15 UTC` (`08:15 KST`), 수동 실행(`workflow_dispatch`), 관련 파일 푸시 시 동작
- **릴리스 파일명** (`Asia/Seoul` 날짜 기준):
  - `YY년MM월DD일(yahoo).mp3`
  - `YY년MM월DD일(yahoo).docx`
  - `YY년MM월DD일(yahoo).md`

## 필수 설정

- GitHub 저장소 **Settings → Secrets and variables → Actions**에 `GEMINI_API_KEY` 등록
- 워크플로 권한: `contents: write` (GitHub Releases 자동 업로드용)
