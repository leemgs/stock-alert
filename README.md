<p align="center">
  <img src="assets/repo-logo.svg" alt="stock-alert logo" width="100%">
</p>


---

# 📈 Stock Alert – Multi-Market Price Monitor

**자동 주식 임계가(상한/하한) 감시 및 이메일·Slack 알림 시스템**

본 프로젝트는

* 국내(KOSPI/KOSDAQ) 및 해외(NASDAQ/NYSE/HK/VN 등) 주요 종목의 실시간 가격을 감시하고,
* 지정된 임계값(`price_down`, `price_up`)을 넘거나 내려갈 때
  **자동으로 이메일과 Slack 채널로 알림**을 전송합니다.
* 또한 **주간 리포트** 및 **GitHub Actions 기반 서버리스 실행**을 지원합니다.

---

## 🔎 한눈에 보기 (At a Glance)

별도 서버 없이 **GitHub Actions**만으로 동작하는 서버리스 주가 감시 파이프라인입니다.
아래 한 장의 그림으로 전체 구조를 파악할 수 있습니다.

```mermaid
flowchart LR
    subgraph SRC["🌐 데이터 소스"]
        YF["Yahoo Finance<br/>(yfinance)"]
        ST["종목 리스트<br/>(data/stock.txt)"]
    end

    subgraph PIPE["📈 stock-alert 파이프라인"]
        direction LR
        C["📥 수집<br/><b>fetch_price</b><br/>실시간 시세 조회"]
        J["⚖️ 판정<br/><b>임계가 비교</b><br/>상/하한 돌파 + Rate-Limit"]
        N["📢 알림<br/><b>Email · Slack</b><br/>HTML 카드 발송"]
        U["🔄 갱신<br/><b>임계값 자동 조정</b><br/>±10% 후 commit/push"]
        C --> J
        J -->|돌파 발생| N
        N --> U
    end

    YF --> C
    ST --> C
    U -.->|"stock.txt 반영"| ST

    style C fill:#dbeafe,stroke:#3b82f6,color:#1e3a8a
    style J fill:#fef3c7,stroke:#f59e0b,color:#78350f
    style N fill:#dcfce7,stroke:#22c55e,color:#14532d
    style U fill:#fae8ff,stroke:#a855f7,color:#581c87
```

| 단계 | 구성 요소 | 한 줄 설명 |
| --- | --- | --- |
| 📥 **수집** | `src/multi_stock_alert.py` · `yfinance` | `data/stock.txt`의 종목별 실시간 시세를 조회 |
| ⚖️ **판정** | 임계가 비교 · Rate-Limit | 하한(`price_down`)/상한(`price_up`) 돌파 여부 판정 및 알림 횟수 제어 |
| 📢 **알림** | `send_email` · `post_slack` | 돌파 시 HTML 이메일과 Slack 채널(#wins/#risk)로 즉시 발송 |
| 🔄 **갱신** | `update_stock_file` · GitHub Actions | 상한 +10% / 하한 −10% 조정 후 `stock.txt`를 자동 commit·push |
| 📆 **리포트** | `src/stock_weekly_report.py` | 매주 토요일 지난 7일 등락률을 요약해 주간 리포트 발송 |

> **핵심 원칙:** *감지는 매시간 자동, 임계값 갱신은 알림 발생 시에만.* 별도 인프라 없이 GitHub Actions 러너에서 전 과정이 완결됩니다.

---

## 🔄 동작 흐름도 (Operation Flow)

알림 1회 실행(매시간) 시 데이터가 흐르는 전체 순서입니다.

```mermaid
sequenceDiagram
    autonumber
    participant CRON as ⏰ GitHub Actions<br/>(1시간 주기)
    participant APP as 📈 multi_stock_alert.py
    participant YF as 🌐 Yahoo Finance
    participant RL as ⚖️ Rate-Limiter
    participant OUT as 📢 Email / Slack
    participant REPO as 🗂️ GitHub Repo

    CRON->>APP: 워크플로 트리거
    APP->>APP: stock.txt 종목·임계값 로드
    loop 종목별 반복
        APP->>YF: 실시간 시세 요청 (fetch_price)
        YF-->>APP: 현재가 반환
        APP->>APP: price_down / price_up 비교
        alt 임계가 돌파 (상한↑ / 하한↓)
            APP->>RL: 발송 가능 여부 확인
            alt 허용 (일일 한도·최소 간격·글로벌 캡 통과)
                RL-->>APP: OK
                APP->>OUT: HTML 이메일 + Slack 알림 발송
                APP->>APP: 임계값 ±10% 조정 (update_stock_file)
            else 차단 (Rate-Limit 초과)
                RL-->>APP: 스킵 (사유 기록)
            end
        else 임계가 이내
            APP->>APP: 알림 없음 (통과)
        end
    end
    APP->>REPO: 변경된 stock.txt 자동 commit & push
    Note over CRON,REPO: 갱신된 임계값으로 다음 실행 시 단계별 추적 지속
```

**흐름 요약**

1. **트리거**: GitHub Actions가 매시 47분(`47 * * * *`)에 상시 실행하고, 한국 장중(평일 09:07~15:52 KST)에는 15분 간격(`7,22,37,52 0-6 * * 1-5`, UTC)으로 추가 실행합니다. (정각은 GitHub 스케줄 지연이 커서 피했습니다.)
2. **로드**: `data/stock.txt`에서 종목·카테고리·임계값(`price_down`/`price_up`)을 읽어옵니다.
3. **수집·판정**: 종목별로 `yfinance` 실시간 시세를 받아 상/하한 돌파 여부를 비교합니다.
4. **Rate-Limit**: 종목당 일일 최대 횟수, 최소 발송 간격, 글로벌 캡을 확인해 과도한 알림을 억제합니다.
5. **알림**: 돌파가 허용되면 HTML 이메일과 Slack(#wins/#risk) 채널로 발송합니다.
6. **자동 갱신**: 돌파한 임계값을 ±10% 조정하고, 변경된 `stock.txt`를 저장소에 자동 commit·push합니다.

---

## 1. 🚀 주요 기능

| 기능                     | 설명                                                   |
| ---------------------- | ---------------------------------------------------- |
| **가격 모니터링**            | Yahoo Finance API(`yfinance`)를 통해 종목별 실시간 시세 수집      |
| **임계가 알림**             | 하한(`price_down`) 이하 또는 상한(`price_up`) 이상일 때 메일/슬랙 발송 |
| **Rate-Limit 제어**      | 하루 종목당 최대 알림 횟수, 최소 알림 간격, 글로벌 알림 캡 제한               |
| **Slack 알림 전송**     | 임계가 도달 시 전용 채널로 실시간 알림 전송            |
| **주간 리포트**             | 주 1회 Slack 리포트 자동 발송 (지난 7일 상/하한 기록 요약)              |
| **GitHub Actions 자동화** | 별도 서버 없이 1시간마다/주 1회 GitHub Actions로 자동 실행 가능         |
| **임계값 자동 업데이트**      | 알림 발생 시 상한가는 10% 상향, 하한가는 10% 하향하여 자동 업데이트 및 깃허브 반영 |
| **stock.txt 웹 에디터**     | 대시보드 [종목 관리](https://leemgs.github.io/stock-alert/#editor) 탭에서 `stock.txt`를 표 또는 텍스트로 직접 편집하고 GitHub에 바로 커밋 |

---

## 2. 📦 프로젝트 구조

```
stock-alert/
├── LICENSE
├── README.md
├── requirements.txt
├── data/
│   └── stock.txt
├── docs/                          # GitHub Pages 대시보드
│   ├── index.html
│   ├── assets/site.js             # 접속 코드 게이트 (initAuth / unlock)
│   ├── assets/stocktxt.js         # stock.txt 파서·형식 검사·병합 (에디터용)
│   └── config/access.json         # 접속 코드의 SHA-256 해시(digest)·version
├── src/
│   ├── multi_stock_alert.py       # 알림 본체 (--validate: stock.txt 형식 검사)
│   ├── sync_thresholds.sh         # 자동 조정된 임계값을 최신 main 의 stock.txt 에 반영·push
│   ├── sync_dashboard.sh          # 대시보드 스냅샷을 stock.txt 와 동기화·push
│   ├── weekly_report.py
│   └── run.sh
└── .github/
    └── workflows/
        ├── stock-daily-report.yml     # 매시 + 한국 장중 15분마다 자동 알림
        ├── dashboard-sync.yml         # stock.txt 수정 시 대시보드 임계값 즉시 동기화
        └── stock-weekly-report.yml # 주간 리포트 (매주 토요일 9시)
```

---

## 3. ⚙️ 설치 및 실행 (로컬 / 서버 환경)

```bash
# 1. 저장소 클론 및 이동
cd /opt/
git clone https://github.com/leemgs/stock-alert.git
cd stock-alert

# 2. 의존성 설치
pip install -r requirements.txt

# 3. 주식 임계값 파일 작성
vi data/stock.txt

# 4. 이메일 설정 및 실행 테스트
# (1) data/email.json 파일에 이메일 정보 설정 (아래 4.1 참고)
# (2) SMTP 비밀번호 환경변수 설정 후 실행
export GMAIL_APP_PASSWORD=your_app_password
python src/multi_stock_alert.py

# 5. 크론 등록 (1시간마다)
0 */1 * * * /opt/stock-alert/src/run.sh
```

---

## 4. 📄 예시 설정

### `stock.txt`

이메일/Slack 감시 및 카테고리 분류를 위해 종목 리스트를 `./data/stock.txt`에 작성합니다. 첫 번째 컬럼(`domain`)에는 종목의 분류(AI, SW, IT, 로봇, 전력, 농업, 건설, 바이오, 기타 등)를 작성합니다.

```csv
domain, company_name, ticker, price_down, price_up, description
AI, Alphabet Inc. Class C, GOOG, 260.00, 420.00, 구글 검색/안드로이드/유튜브 및 AI 연구(DeepMind)
SW, Microsoft, MSFT, 300.00, 600.00, OS(Windows)/클라우드(Azure)/오피스 소프트웨어 및 생성형 AI(Copilot)
IT, Samsung Electronics, 005930.KS, 60000.00, 384326.25, 메모리 반도체/스마트폰/디스플레이 및 가전 글로벌 선도 기업
로봇, 두산로보틱스, 454910.KS, 88000.00, 132000.00, 협동로봇 - 글로벌 최고 수준의 협동로봇 및 스마트 팩토리 자동화 솔루션
```

### `email.json` (이메일 설정 파일)

유지보수 및 운영 편의성을 위해 민감정보인 `GMAIL_APP_PASSWORD`를 제외한 나머지 이메일/SMTP 설정은 `./data/email.json` 파일에서 관리합니다.

```json
{
  "_comment": "receiver의 이메일 주소는 회사 이메일의 경우에 회사 방화벽에서 이메일의 수신자체를 막거나, 스팸함으로 분류되는 경우가 많습니다.",
  "smtp_host": "smtp.gmail.com",
  "smtp_port": 587,
  "smtp_user": "leemgs@gmail.com",
  "sender": "leemgs@gmail.com",
  "receivers": [
    "leemgs@gmail.com",
    "khs7516@gmail.com"
  ]
}
```

### 환경 변수 및 GitHub Secrets

* **`GMAIL_APP_PASSWORD`**: 보안 유지를 위해 환경변수(로컬 실행 시) 또는 **GitHub Secrets**(GitHub Actions 실행 시)로 설정합니다.
* **`SLACK_WEBHOOK_URL`**: Slack 알림 연동을 원할 경우 환경변수 또는 **GitHub Secrets**에 등록하여 사용합니다.

---

## 5. ☁️ GitHub Actions 서버리스 자동화

이 프로젝트는 별도 서버 없이 GitHub Actions로 자동 실행할 수 있습니다.
레포에 포함된 워크플로 파일:

* `.github/workflows/stock-daily-report.yml` → **매시 + 한국 장중 15분마다 자동 알림 (상/하한 돌파)**
* `.github/workflows/stock-weekly-report.yml` → **매주 토요일 09:00 KST 주간 동향 리포트**
* `.github/workflows/dashboard-sync.yml` → **`data/stock.txt` 가 바뀌면 대시보드(`docs/data/history.json`)의 임계값을 시세 재수집 없이 즉시 일치**
  (알림 워크플로의 ±10% 자동 조정은 같은 스크립트 `src/sync_dashboard.sh` 로 바로 반영되며, 매 실행마다 한 번 더 수렴시킵니다)

### 1️⃣ Secrets 및 Variables 등록 (Settings → Secrets and variables → Actions)

이메일 설정을 `./data/email.json` 파일에서 관리하게 됨으로써, GitHub 설정에서는 **`GMAIL_APP_PASSWORD`** (이메일 비밀번호) 및 **`SLACK_WEBHOOK_URL`** 만 **Repository Secrets**에 등록하시면 됩니다.

#### 🔒 Repository Secrets (보안 정보)
| Key | 필수여부 | 기본값(Default) | 설명 |
| --- | --- | --- | --- |
| `GMAIL_APP_PASSWORD` | 필수 | (없음) | 이메일 발송용 Gmail 앱 비밀번호(App Password) |
| `SLACK_WEBHOOK_URL` | 선택 | (없음) | Slack 웹훅 URL |

#### ⚙️ Repository Variables (일반 설정 정보)
| Key | 필수여부 | 기본값(Default) | 설명 |
| --- | --- | --- | --- |
| `UPDATE_THRESHOLD_DOWN_PERCENT`| 선택 | `10` | 하한가 자동 하향 폭 (%) |
| `UPDATE_THRESHOLD_UP_PERCENT` | 선택 | `10` | 상한가 자동 상향 폭 (%) |

### 2️⃣ 워크플로 실행 확인

```bash
# 수동 트리거
gh workflow run "Daily Stock Report (1-hour)"
gh workflow run "Weekly Stock Report (Saturday 9 AM)"
```

이메일이 오지 않을 때는 Actions에서 **Daily Stock Report (1-hour)**를 수동 실행하고
`test_email`을 체크합니다. 테스트 실행이 실패하면 해당 실행의 `Run alerts` 로그에서
`GMAIL_APP_PASSWORD` 누락, Gmail 앱 비밀번호 만료/폐기, SMTP 인증·네트워크 오류를 확인합니다.
일반 감시 실행도 SMTP 필수 설정이 없거나 실제 임계 알림 발송이 실패하면 성공으로
처리하지 않으므로, GitHub Actions의 실패 상태에서 장애를 바로 확인할 수 있습니다.

> **📮 이메일 전송 실패 시 GitHub 이슈 자동 등록:** `GMAIL_APP_PASSWORD`(Gmail 앱
> 비밀번호)로 SMTP 발송이 실패하면, 발생 시각·SMTP 호스트/계정·수신자·오류 메시지·
> 워크플로 실행 링크를 담은 **GitHub 이슈가 자동으로 생성**됩니다(라벨: `email-failure`).
> 매시간 실행으로 이슈가 중복되지 않도록, 동일 라벨의 열린 이슈가 이미 있으면 새 이슈
> 대신 **댓글로 실패 내역을 이어붙입니다**. 이 기능은 워크플로의 기본 제공 토큰
> (`secrets.GITHUB_TOKEN`)과 `issues: write` 권한으로 동작하며, 별도 설정이 필요 없습니다.
> (로컬 실행 등 `GITHUB_TOKEN`이 없는 환경에서는 이슈 등록을 조용히 건너뜁니다.)

> **알림 유실 방지:** 메일 전송에 성공한 뒤에만 중복 방지 상태와 상·하한 임계값을
> 소비합니다. SMTP 장애가 발생하면 임계값을 그대로 유지해 다음 스케줄 실행에서
> 다시 발송을 시도합니다. `data/state.json`과 `data/history.json`은 Actions cache에
> 함께 보존되어 실행 간 일일 중복 방지와 rate-limit도 이어집니다.

### 3️⃣ 실행 주기 (UTC 기준)

* 알림: `47 * * * *` → 매시 47분 상시 실행 + `7,22,37,52 0-6 * * 1-5` → 한국 장중(평일 09:07~15:52 KST) 15분마다
  (GitHub 스케줄은 보장되지 않아 실제 실행이 크게 줄어들 수 있습니다 → 아래 4️⃣ 외부 스케줄러 참고)
* 리포트: `0 0 * * 6` → 매주 토요일 09:00 (KST)

### 4️⃣ (권장) 외부 스케줄러로 실행 시각 보장하기

GitHub Actions 의 `schedule` 은 **best-effort** 입니다. 부하가 큰 시간대에는 실행이 늦어지거나 건너뛰어져서,
설정은 "매시 + 장중 15분"이어도 실제로는 **하루 몇 번**만 도는 경우가 많습니다. 알림은 "실행되는 순간의 가격"으로
판정하므로 실행이 드물면 장중에 잠깐 임계값을 넘었다 돌아온 경우를 놓칠 수 있습니다.

해결책은 **외부 스케줄러가 정해진 시각에 GitHub API(`workflow_dispatch`)로 워크플로를 직접 실행**시키는 것입니다.

* GitHub 의 `schedule` 은 **그대로 두세요**(예비 수단). 두 경로가 겹쳐 실행돼도 안전합니다 —
  같은 날 같은 알림은 `DAILY_DEDUP` 으로, 종목·방향당 하루 2회·최소 60분 간격으로 제한되고, 워크플로 `concurrency` 로 동시에 둘 이상 실행되지 않습니다(대기 중인 중복 실행은 최신 것으로 대체).
* 서버 없이 쓸 수 있는 무료 서비스(예: cron-job.org, Cloudflare Workers Cron Trigger)나 자신의 서버 `crontab` 모두 가능합니다.

#### ① 토큰 발급 (최소 권한)

GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**

| 항목 | 값 |
| --- | --- |
| Repository access | **Only select repositories** → 이 저장소만 선택 |
| Repository permissions | **Actions: Read and write** (그 외 권한은 추가하지 않음. `Metadata: Read-only` 는 자동 포함) |
| Expiration | 만료일 지정 (예: 90일) — 만료 전에 교체해야 알림 호출이 끊기지 않습니다 |

> ⚠️ 이 토큰은 저장소의 워크플로를 실행·취소할 수 있습니다. **저장소·README·이슈에 절대 붙여 넣지 말고**, 스케줄러의 비밀 값(헤더/시크릿) 저장 기능에만 넣으세요.
> 유출이 의심되면 즉시 같은 화면에서 폐기(Delete)하세요.

#### ② 호출 테스트 (curl)

```bash
curl -i -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer <발급한_토큰>" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  https://api.github.com/repos/<owner>/<repo>/actions/workflows/stock-daily-report.yml/dispatches \
  -d '{"ref":"main"}'
```

* `<owner>/<repo>` 는 본인 저장소로 바꿉니다 (예: `leemgs/stock-alert`).
* **성공은 `HTTP 204`(본문 없음)** 입니다. 곧바로 저장소 **Actions 탭**에 `event: workflow_dispatch` 실행이 생깁니다.
* ⚠️ 본문에 `inputs` 를 넣지 마세요. 특히 `{"ref":"main","inputs":{"test_email":"true"}}` 는 임계값과 무관하게 **테스트 메일을 발송**합니다.
  (평소 호출은 `{"ref":"main"}` 만 보냅니다. 임계값을 넘은 종목이 없으면 메일은 나가지 않습니다.)

#### ③ 스케줄러 등록 — cron-job.org 예시

작업(Cron job)을 아래 값으로 만듭니다. (화면 이름은 서비스마다 조금씩 다를 수 있습니다.)

| 항목 | 값 |
| --- | --- |
| URL | ②의 `.../dispatches` 주소 |
| 요청 방식 | `POST` |
| 헤더 | `Accept: application/vnd.github+json` · `Authorization: Bearer <토큰>` · `X-GitHub-Api-Version: 2022-11-28` |
| 요청 본문 | `{"ref":"main"}` |
| 성공 판정 | HTTP `204` |
| 실패 알림 | 켜기 (토큰 만료·권한 오류를 바로 알 수 있습니다) |

두 개의 작업을 권장합니다. 시간대는 반드시 **Asia/Seoul** 로 지정하세요.

| 작업 | 요일 | 시 | 분 | 용도 |
| --- | --- | --- | --- | --- |
| 한국 장중 | 월~금 | 9~15 | 0,10,20,30,40,50 | 09:00~15:50, 10분마다 (마감 15:30 이후 종가 반영 포함) |
| 상시 | 매일 | 매시 | 20 | 미국·일본·홍콩·코인 등 나머지 종목 점검 |

> `crontab` 표기로는 한국 장중 = `*/10 9-15 * * 1-5`, 상시 = `20 * * * *` (모두 KST 기준) 입니다.

#### 대안 A — Cloudflare Workers Cron Trigger

토큰은 Worker 의 **Secret**(`GH_TOKEN`)으로 저장합니다. (Cloudflare 크론은 **UTC** 기준입니다.)

```js
// src/index.js
export default {
  async scheduled(event, env, ctx) {
    const res = await fetch(
      "https://api.github.com/repos/<owner>/<repo>/actions/workflows/stock-daily-report.yml/dispatches",
      {
        method: "POST",
        headers: {
          "Accept": "application/vnd.github+json",
          "Authorization": `Bearer ${env.GH_TOKEN}`,
          "X-GitHub-Api-Version": "2022-11-28",
          "User-Agent": "stock-alert-scheduler",   // GitHub API 는 User-Agent 가 필수입니다
        },
        body: JSON.stringify({ ref: "main" }),
      },
    );
    if (res.status !== 204) throw new Error(`dispatch failed: ${res.status} ${await res.text()}`);
  },
};
```

```toml
# wrangler.toml  (UTC 기준: 한국 09:00~15:50 = 00:00~06:50 UTC)
[triggers]
crons = ["*/10 0-6 * * 1-5", "20 * * * *"]
```

#### 대안 B — 직접 운영하는 서버의 crontab

```bash
# crontab -e   (토큰은 chmod 600 파일에 두고 읽어서 사용하세요)
CRON_TZ=Asia/Seoul
*/10 9-15 * * 1-5  . $HOME/.stock-alert-token && curl -s -o /dev/null -w "%{http_code}\n" -X POST -H "Accept: application/vnd.github+json" -H "Authorization: Bearer $GH_TOKEN" -H "X-GitHub-Api-Version: 2022-11-28" https://api.github.com/repos/<owner>/<repo>/actions/workflows/stock-daily-report.yml/dispatches -d '{"ref":"main"}'
20 * * * *         . $HOME/.stock-alert-token && curl -s -o /dev/null -w "%{http_code}\n" -X POST -H "Accept: application/vnd.github+json" -H "Authorization: Bearer $GH_TOKEN" -H "X-GitHub-Api-Version: 2022-11-28" https://api.github.com/repos/<owner>/<repo>/actions/workflows/stock-daily-report.yml/dispatches -d '{"ref":"main"}'
```

`~/.stock-alert-token` 에는 `export GH_TOKEN=<토큰>` 한 줄만 둡니다. (`CRON_TZ` 를 지원하지 않는 cron 이면 서버 시간대에 맞춰 시각을 환산하세요.)

#### ④ 동작 확인과 문제 해결

1. 스케줄러의 **지금 실행(Run now)** 으로 한 번 호출합니다.
2. 저장소 **Actions 탭 → Daily Stock Report** 에 `workflow_dispatch` 실행이 생기고 성공하면 완료입니다.
3. 며칠 뒤 실행 이력에서 `workflow_dispatch` 실행이 장중에 10분 간격으로 쌓이는지 확인하세요.

| 응답 | 원인 / 조치 |
| --- | --- |
| `204` | 정상 |
| `401` | 토큰이 틀렸거나 **만료/폐기**됨 → 새 토큰 발급 후 스케줄러의 헤더 값 교체 |
| `403` | 토큰에 **Actions: Read and write** 권한이 없음 (또는 조직 정책이 토큰 사용을 막음) |
| `404` | 저장소·워크플로 파일명 오타, 또는 토큰의 Repository access 에 이 저장소가 빠져 있음 |
| `422` | `ref` 브랜치가 없거나, 해당 워크플로에 `workflow_dispatch` 트리거가 없음 |

---

## 6. 🔄 임계값 자동 업데이트 및 깃허브 반영

알림이 발생하면 다음 단계의 모니터링을 위해 임계값이 자동으로 조정됩니다.

1.  **임계값 자동 조정**:
    *   **상한 돌파 시**: 현재 상한가(`price_up`)에서 **10% 상향**된 금액으로 업데이트
    *   **하한 돌파 시**: 현재 하한가(`price_down`)에서 **10% 하향**된 금액으로 업데이트
2.  **깃허브 자동 반영**:
    *   수정된 `stock.txt` 파일은 GitHub Actions 워크플로우를 통해 자동으로 **commit 및 push**되어 레포지토리에 반영됩니다.
    *   이를 통해 별도의 수동 수정 없이도 지속적인 가격 추적 및 단계별 알림이 가능합니다.
3.  **동작 보장 규칙**:
    *   임계값은 **알림 메일 발송이 성공한 경우에만** 조정됩니다. 메일이 실패하면 값과 상태를 그대로 두어 다음 실행에서 같은 알림을 다시 시도합니다.
    *   가격이 임계값을 크게 뛰어넘어(갭 하락/급등) ±10% 조정한 값마저 이미 돌파된 상태라면, **현재가 기준 ±10%** 로 조정합니다(매일 같은 알림이 반복되는 것을 방지).
    *   조정분은 push 직전에 **최신 `main`의 `stock.txt`에 다시 적용**합니다(`src/sync_thresholds.sh`). 실행 도중 에디터로 `stock.txt`를 고쳐도 충돌하지 않으며, 같은 종목의 값을 사용자가 직접 바꿨다면 **사용자 값이 우선**합니다.

### ✏️ 대시보드에서 `stock.txt` 편집하기

[종목 관리 탭](https://leemgs.github.io/stock-alert/#manage)에서 두 가지 방법으로 고칠 수 있습니다.

| 방법 | 설명 |
| --- | --- |
| **표로 편집** | 종목별 추가·수정·삭제. “변경 내용 GitHub에 커밋”을 누르면 GitHub의 최신 `stock.txt`에 **바꾼 필드만** 병합해 커밋합니다(주석·줄 순서·봇이 조정한 다른 값 보존). |
| **stock.txt 직접 편집** ([#editor](https://leemgs.github.io/stock-alert/#editor)) | GitHub의 최신 파일을 불러와 텍스트로 편집. 줄 번호와 함께 형식 오류(숫자 오타, 하락≥상승, 중복 티커 등)를 즉시 표시하고, 오류가 없을 때만 커밋할 수 있습니다. `Ctrl/⌘+S` 로 커밋. |

*   커밋에는 **GitHub 연결 설정**의 Personal Access Token이 필요합니다. 이 저장소만 선택한 Fine-grained 토큰(**Contents: Read and write**)을 권장하며, 토큰은 해당 브라우저에만 저장됩니다.
*   불러온 뒤 그 사이 파일이 바뀌었다면(봇의 자동 조정 등) 덮어쓰지 않고 커밋을 거절합니다. 다시 불러온 뒤 반영하세요. 작성 중인 내용은 브라우저에 임시 보관됩니다.
*   커밋하면 `Dashboard Sync` 워크플로가 형식을 검사하고(`python src/multi_stock_alert.py --validate`), 임계값·새 종목·삭제를 1~3분 안에 대시보드에 반영합니다.

---

## 7. 📊 알림 예시

### 이메일 (Premium HTML)

본 시스템은 가독성이 뛰어난 HTML 형식을 지원합니다.
- **상한 돌파**: 강렬한 빨간색 카드로 강조
- **하한 돌파**: 신중한 파란색 카드로 강조
- **반응형 디자인**: 모바일 및 데스크톱 이메일 클라이언트 최적화

<img src="img/gmail-stock-alert.jpg" alt="Stock Alert Email Screenshot" width="600" />

```text
Subject: [Stock Alert] 임계 도달 종목 (상/하한)
```

### Slack (#wins)

> :small_red_triangle: **상한 돌파**
>
> * *Nvidia* `NVDA`: `1250 ≥ 1200`

### Slack (#risk)

> :small_red_triangle_down: **하한 돌파**
>
> * *KakaoBank* `323410.KS`: `23,800 ≤ 25,000`

---

## 8. 📆 주간 리포트 예시 (Premium HTML)

주간 리포트는 한눈에 들어오는 요약 표와 통계 그리드를 제공합니다.

```text
[Weekly Summary Report]
- 기간: 2025-10-13 ~ 2025-10-20
- 총 알림: 12건 (상 7 / 하 5)
- 종목별 발생 횟수 데이터 테이블 포함
```

### 🔍 주간 증감 추이 계산 방식

주간 리포트에 표시되는 증감 추이 수치는 로컬 로그 파일에 의존하지 않고, 리포트 생성 시점에 실시간으로 시장 데이터를 조회하여 산출됩니다.

1. **데이터 수집**: `yfinance` API(`history(period="5d")`)를 호출하여 각 종목의 최근 5영업일(1주일) 주가 이력을 실시간으로 불러옵니다.
2. **비교 기준**: 불러온 데이터 중 **첫 번째 날의 종가(시작가)**와 **마지막 날의 종가(현재가)**를 추출합니다.
3. **등락률 계산**: `((현재가 - 시작가) / 시작가) * 100` 공식을 적용하여 해당 주간의 정확한 퍼센트(%) 등락률을 계산하고 리포트에 반영합니다.

---

## 9. 🧩 GitHub Actions YAML

| 파일명                            | 설명                                          |
| ------------------------------ | ------------------------------------------- |
| `.github/workflows/stock-daily-report.yml` | 1시간마다 주식 가격 알림 실행                           |
| `.github/workflows/stock-weekly-report.yml` | 매주 토요일 09시(KST) 주간 리포트 생성                   |
| **GitHub Secrets**             | 민감정보(SMTP, Slack Webhook 등)는 Secrets를 통해 주입 |

> Actions 러너는 매 실행마다 초기화되므로,
> `history.json` 보존에는 `actions/cache` 또는 외부 스토리지(S3, Redis 등) 연동을 권장합니다.

---

## 🔐 홈페이지 접속 코드 (간단 접근 제한)

대시보드(GitHub Pages)는 **초대받은 사용자를 위한 정보 공간**입니다. 접속 코드를 아는 사용자만 화면을 볼 수 있도록 간단한 코드 게이트를 둡니다.

* 구현: `docs/assets/site.js` 의 `initAuth()` / `unlock()`
* 설정: `docs/config/access.json` 에 **접속 코드의 SHA-256 해시(`digest`)와 `version`만** 저장합니다 (평문 코드는 저장하지 않습니다).
  `digest` 는 문자열 1개 또는 **배열(접속 코드 여러 개)** 이며, 기본 설정은 2개의 코드를 허용합니다.
* 동작: 입력한 코드를 브라우저에서 SHA-256 으로 해시해 `access.json` 의 `digest` 와 비교하고, 일치하면 `sessionStorage` 에 접근 허용 상태를 기록합니다. 탭/브라우저를 닫으면 다시 입력해야 하며, 화면 우상단 **🔒 잠금** 버튼으로 바로 잠글 수도 있습니다.
* 설정 파일(`access.json`)을 읽지 못하면 열어 주지 않습니다(fail-closed).

> ⚠️ **정적 사이트의 간단한 접근 제한이며, 민감정보 보호 목적이 아닙니다.** 해시가 클라이언트에 노출되므로(누구나 `access.json` 을 볼 수 있음) 진짜 보안 경계로 사용하지 마세요.
> 대시보드 데이터(`docs/data/history.json`)도 URL 로 직접 접근하면 읽을 수 있습니다.
>
> 해시가 공개되고 SHA-256 은 빠르게 계산되므로, **짧거나 규칙적인 코드(단어+숫자 등)는 해시만 보고 누구나 역산할 수 있습니다.** 기본 코드는 임시값으로 보고, 외부에 공개된 사이트라면 **추측하기 어려운 긴 값(12자 이상 무작위)** 으로 교체하세요.

### 접속 코드 변경 방법

1. 새 코드를 정합니다. (앞뒤 공백이 없는 값을 사용하세요. 입력 시 앞뒤 공백은 무시됩니다.)
2. SHA-256 해시를 계산합니다.

   ```bash
   node -e "const c=require('crypto');console.log(c.createHash('sha256').update('새코드').digest('hex'))"
   ```

3. `docs/config/access.json` 의 `digest` 값을 교체하고 `version` 을 올립니다. (코드를 여러 개 두려면 `digest` 를 배열로 두고 해당 항목을 교체/추가/삭제합니다.)

   ```json
   {
     "digest": ["<코드 1의 64자리 해시>", "<코드 2의 64자리 해시>"],
     "version": 2
   }
   ```

   (코드가 1개뿐이면 `"digest": "<64자리 해시>"` 처럼 문자열로 써도 됩니다.)

> `version` 을 올리거나, 세션을 연 코드의 해시를 `digest` 에서 빼면 이미 접속해 있던 세션도 다음 새로고침 때 다시 코드를 요구합니다. 변경 후 GitHub Pages 에 반영되기까지 1~2분 걸릴 수 있습니다. 새 코드의 평문은 저장소에 커밋하지 마세요.

---

## 10. 사용 상황별 추천

* 히스토리컬 주가(일별)만 필요할 때 → yfinance 혹은 pandas-datareader
* 실시간 혹은 분단위 데이터 + 기술지표까지 필요할 때 → alpha_vantage
* 국내/해외 다양한 시장(주식, ETF, 지수 등)에서 범용적 데이터 필요할 때 → investpy
* 간단하게 현재가만 빠르게 조회할 때 → stockquotes



## 11. 🧠 Credits

* Developed by [Geunsik Lim](https://github.com/leemgs)
* Powered by **Python 3.11 + GitHub Actions + Yahoo Finance API**


## 12. Reference
* https://comp.wisereport.co.kr/company/c1070001.aspx?cmp_cd=005930&cn (삼성 임원 주식 보유현황)
* https://pypi.org/project/yfinance/ (Yahoo Finance 파이썬 라이브러리)
  - Ticker (22310.KQ)으로 조회 - https://finance.yahoo.com/quote/223310.KQ/

---

### 대시보드 텍스트 편집기 오프라인 테스트

`node --test test/test_stocktxt_keys.js` 명령으로 합성 데이터만 사용하는
텍스트 편집기의 특수 문자열 키 검증·병합·차이 계산 회귀 테스트를 실행할 수 있습니다.
이 테스트는 네트워크나 실제 종목 설정을 사용하지 않습니다.
