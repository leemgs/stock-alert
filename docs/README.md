# stock-alert docs

> `docs/`는 GitHub Pages로 공개되는 **Stock Alert 대시보드**입니다. 단일 페이지 `index.html`이 `data/history.json` 스냅샷을 읽어 종목별 가격 기록과 알림 구간을 보여 주고, **종목 관리** 탭에서 저장소의 `data/stock.txt`를 직접 고쳐 커밋할 수 있습니다. 이 문서는 폴더 안 파일들과 워크플로 4개가 어떻게 이어지는지 한 장으로 정리한 안내판입니다.

> [!NOTE]
> 이 README는 대시보드 본체가 아닙니다. 대시보드의 값은 알림 판정용 기록이며 **실시간 체결값이나 투자 판단·주문 지시가 아닙니다**(대시보드 화면 문구).

---

## 한눈에 보기

| 항목 | 값 | 근거 |
|---|---|---|
| 페이지 | **1개** — `index.html` (탭 2개: 📊 대시보드 · ✏️ 종목 관리) | `docs/index.html` `data-tab` |
| 스크립트 | `assets/site.js`(접속 게이트), `assets/stocktxt.js`(stock.txt 파서·검사) | `index.html`의 `<script>` |
| 데이터 파일 | `data/history.json` — 대시보드 스냅샷 | `index.html`의 `fetch("data/history.json")` |
| 스냅샷 생성 | `dashboard-data.yml` — cron `0 7,22 * * *` (UTC, 하루 2회) → `src/generate_dashboard_data.py` | `.github/workflows/dashboard-data.yml` |
| 임계값 동기화 | `dashboard-sync.yml`(stock.txt push 시) + `stock-daily-report.yml`이 `src/sync_dashboard.sh` 호출 | 각 워크플로 |
| 접근 제한 | 접속 코드 게이트 (해시만 저장, 설정 로드 실패 시 열지 않음) | `config/access.json`, 루트 README "홈페이지 접속 코드" |

### 데이터 스냅샷 (산출, 2027-01-02 기준)

`docs/data/history.json`의 구조만 세었습니다. 가격·등락 값은 옮기지 않았고, 봇이 하루 여러 번 갱신합니다.

| 항목 | 값 | 근거 |
|---|---|---|
| 생성 시각 | 2027-01-02T11:26 KST | `generated_at` |
| 종목 수 | **74** (`count`와 `tickers` 키 수 일치) | `count`, `tickers` |
| 수집 설정 | 기간 `5y`, 간격 `1wk` | `period`, `interval` |
| 시계열 범위 | 2021-12-27 ~ 2027-01-02 (주봉 262개인 종목 63개) | `tickers.*.series` 첫·끝 날짜 |
| 도메인 | 11개 | `domains` |
| 통화 | KRW 39 · USD 28 · JPY 4 · HKD 1 · CNY 1 · VND 1 | `tickers.*.currency` |
| 수집 오류 | 0건 | `errors` |

```mermaid
xychart-beta
    title "도메인별 종목 수 (산출, 2027-01-02 기준)"
    x-axis [ "로봇", "IT", "ETF", "기타", "AI", "농업", "항공", "전력", "바이오", "SW", "건설" ]
    y-axis "종목" 0 --> 25
    bar [23, 9, 8, 7, 6, 6, 6, 3, 3, 2, 1]
```

<details><summary>종목 레코드 필드 18개</summary>

`ticker`, `name`, `domain`, `sector`, `industry`, `desc`, `website`, `currency`, `current`, `prev_close`, `change_pct`, `week52_low`, `week52_high`, `market_cap`, `down`, `up`, `series`(`[날짜, 값]` 목록), `news`

`down`·`up`·`name`·`domain`·`desc`는 `data/stock.txt`에서 파생되는 값이라 `src/sync_dashboard.sh`가 시세 호출 없이 맞춥니다(`dashboard-sync.yml` 주석).

</details>

---

## 페이지 맵

| 탭 (`index.html`) | 머리 / 구역 | 보여 주는 것 |
|---|---|---|
| 🔒 접속 게이트 | — | 접속 코드 입력, 우상단 🔒 잠금 버튼 |
| 📊 대시보드 | "알림 구간 한눈에 보기" | 하락알림 · 알림 없음 · 상승알림 판정 개념도(실제 시세 아님), 대시보드 읽는 방법 3단계 |
| 〃 | 종목 목록 | 도메인·검색·기간 필터, 정렬(도메인순 · 등락률 · 이름순 · 알림구간 우선), 알림 구간만 보기, 목표가 비교 막대, 기간별 차트 · 52주 범위, ⬇ CSV 내보내기 |
| ✏️ 종목 관리 | ▦ 표로 편집 | 종목 추가·수정·삭제 → "변경 내용 GitHub에 커밋"(바꾼 필드만 병합) |
| 〃 | 📝 stock.txt 직접 편집 (`#editor`) | GitHub 최신 파일 불러오기, 줄 번호와 형식 오류 표시, 오류 없을 때만 커밋(`Ctrl/⌘+S`) |
| 〃 | ⚙️ GitHub 연결 설정 | Owner · Repo · Branch · 파일 경로 · PAT(이 브라우저에만 저장) · 연결 테스트 |

---

## 데이터 흐름

```mermaid
flowchart LR
    subgraph GA["⏰ GitHub Actions"]
        DD["dashboard-data.yml<br/>하루 2회"]
        DR["stock-daily-report.yml<br/>매시 47분 + 장중 15분"]
        DS["dashboard-sync.yml<br/>stock.txt push 시"]
        WR["stock-weekly-report.yml<br/>토요일 09:00 KST"]
    end
    YF["Yahoo Finance<br/>yfinance"]
    ST[("data/stock.txt<br/>종목 · 목표가")]
    GEN["src/generate_dashboard_data.py"]
    ALERT["src/multi_stock_alert.py<br/>판정 · 알림"]
    THR["src/sync_thresholds.sh<br/>±10% 조정 반영"]
    SYNC["src/sync_dashboard.sh"]
    HJ[("docs/data/history.json")]
    OUT["Email · Slack"]
    subgraph WEB["🌐 docs/index.html"]
        GATE["assets/site.js"]
        DASH["📊 대시보드 탭"]
        EDIT["✏️ 종목 관리 탭<br/>assets/stocktxt.js"]
    end
    ACC[("config/access.json<br/>해시만 저장")]

    DD --> GEN
    YF --> GEN
    ST --> GEN
    GEN --> HJ
    DR --> ALERT
    YF --> ALERT
    ALERT --> OUT
    ALERT --> THR --> ST
    DR --> SYNC
    DS -- "--validate 후" --> SYNC
    ST --> SYNC --> HJ
    WR --> OUT
    ACC --> GATE --> DASH
    HJ -- "fetch" --> DASH
    EDIT -- "PAT로 커밋" --> ST
```

> [!TIP]
> 알림 워크플로가 `GITHUB_TOKEN`으로 push하면 GitHub 정책상 `dashboard-sync.yml`이 발동하지 않으므로, `stock-daily-report.yml`이 같은 `src/sync_dashboard.sh`를 직접 호출합니다(`dashboard-sync.yml` 주석).

---

## 기능 카드

| | 기능 | 설명 | 근거 |
|---|---|---|---|
| 🚦 | 알림 구간 개념도 | 현재값 ≤ 하단 기준이면 하락알림, ≥ 상단 기준이면 상승알림, 시세 누락은 판정하지 않음 | 대시보드 화면 문구 |
| 📈 | 기간별 차트 · 52주 범위 | 과거 가격 기록과 52주 최저·최고 (예측치 아님) | 〃 |
| 📏 | 목표가 비교 막대 | 현재값이 하단·상단 사이 어디인지, 범위 밖은 양 끝에 고정 | 〃 |
| 🔎 | 필터 · 정렬 · CSV | 도메인·검색·기간, 5가지 정렬, CSV 내보내기 | `index.html` |
| ✏️ | stock.txt 웹 에디터 | 표 편집 또는 텍스트 편집 후 바로 커밋, 충돌 시 덮어쓰지 않고 거절 | 루트 README "대시보드에서 stock.txt 편집하기" |
| 🔄 | 자동 반영 | 커밋 후 `Dashboard Sync`가 형식 검사·임계값·새 종목·삭제를 1~3분 안에 반영 | 〃 |
| 🔐 | 접속 게이트 | 코드를 브라우저에서 해시해 비교, 탭 단위(`sessionStorage`) 기억 | 루트 README "홈페이지 접속 코드" |

> [!WARNING]
> 접속 게이트는 정적 사이트의 간단한 접근 제한입니다. `docs/data/history.json`도 URL로 직접 읽을 수 있습니다(루트 README).

---

## 갱신·실행 단계

```mermaid
sequenceDiagram
    autonumber
    participant U as 사용자
    participant ED as 종목 관리 탭
    participant R as main 브랜치
    participant DS as dashboard-sync.yml
    participant DB as 대시보드 탭
    U->>ED: 종목·목표가 수정
    ED->>R: data/stock.txt 커밋 (PAT)
    R-->>DS: push (paths data/stock.txt)
    DS->>DS: multi_stock_alert.py --validate
    DS->>R: sync_dashboard.sh --fetch-missing → history.json 커밋
    R-->>DB: 1~3분 안에 반영
```

1. **PAT 준비** — 이 저장소만 선택한 Fine-grained 토큰(Contents: Read and write) → ⚙️ GitHub 연결 설정에 입력.
2. **종목 편집** — ✏️ 종목 관리 탭에서 표 또는 `#editor`로 고친 뒤 커밋.
3. **스냅샷 수동 갱신** — Actions → *Dashboard Data (twice daily)* → Run workflow, 또는 로컬 `python src/generate_dashboard_data.py`.
4. **로컬 검사** — `python src/multi_stock_alert.py --validate`, 에디터 오프라인 테스트는 루트 README "대시보드 텍스트 편집기 오프라인 테스트".

---

## 폴더 트리

```
docs/
├── index.html           대시보드 + 종목 관리 단일 페이지
├── assets/
│   ├── site.js          접속 코드 게이트
│   └── stocktxt.js      stock.txt 파싱·형식 검사
├── config/access.json   접속 코드 해시 설정
├── data/history.json    대시보드 스냅샷 (봇 자동 커밋)
└── README.md            이 안내판
```

## 어디서부터 읽을까

1. **대시보드를 읽는다** → 화면 상단의 갱신 시각과 수집 종목 수부터 확인(대시보드 읽는 방법 1단계).
2. **목표가를 바꾸고 싶다** → [갱신·실행 단계](#갱신실행-단계) 1~2번.
3. **화면 값이 stock.txt와 다르다** → `Dashboard Sync` 실행 기록과 `src/sync_dashboard.sh`.
4. **알림이 언제 오나** → 루트 README "실행 주기 (UTC 기준)"와 "외부 스케줄러로 실행 시각 보장하기".
