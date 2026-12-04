#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stock Alert Bot
- BASE: /opt/stock_alert
- INFO_TYPE: "info" (default) or "fast_info"
- History mode (K3): auto — disabled on CI/GitHub Actions, enabled otherwise.

Files under /opt/stock_alert:
  - multi_stock_alert.py  (this script)

  - stock.txt             (CSV-like lines: loc, name, ticker, price_down, price_up)
  - state.json            (runtime state)
  - history.json          (recent alerts log; auto-disabled on CI)
"""
import copy, os, re, sys, csv, json, math, smtplib, ssl, datetime, traceback
from html import escape as _esc
from pathlib import Path
from email.mime.text import MIMEText

import yfinance as yf
import pytz
import requests

# ---------- Paths / Constants ----------
# 기본 경로는 스크립트 위치 기준 상위 디렉토리의 data 폴더로 설정 (환경변수로 오버라이드 가능)
BASE_DIR = Path(__file__).resolve().parent.parent
BASE = Path(os.getenv("STOCK_ALERT_BASE", BASE_DIR / "data"))
CONFIG_PATH = BASE / "config.txt"
STOCKS_PATH = BASE / "stock.txt"
STATE_PATH  = BASE / "state.json"
HISTORY_PATH= BASE / "history.json"
LOG_PREFIX  = "[STOCK-ALERT] "
GITHUB_URL = "https://github.com/leemgs/stock-alert"
HOMEPAGE_URL = "https://leemgs.github.io/stock-alert/"
GITHUB_API = "https://api.github.com"
# 이메일 발송 실패 시 자동 등록되는 GitHub 이슈에 붙는 라벨
EMAIL_FAIL_LABEL = "email-failure"


# ---------- Helpers: env / CI detection ----------
def _is_ci_like_env() -> bool:
    # GitHub Actions exposes GITHUB_ACTIONS=true and CI=true
    ga = os.getenv("GITHUB_ACTIONS", "").lower() == "true"
    ci = os.getenv("CI", "").lower() == "true"
    return ga or ci

# ---------- Config ----------
def load_kv(path: Path) -> dict:
    kv={}
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            s=raw.strip()
            if not s or s.startswith("#") or "=" not in s: continue
            k,v=s.split("=",1); kv[k.strip()]=v.strip()
            
    # 환경변수 우선 병합
    for k, v in os.environ.items():
        if k not in kv and v.strip() != "":
            kv[k] = v.strip()
            
    return kv

def load_config(path: Path)->dict:
    c = load_kv(path)
    
    # email.json 로드하여 병합 (존재하는 경우)
    email_json_path = path.parent / "email.json"
    if email_json_path.exists():
        try:
            with open(email_json_path, "r", encoding="utf-8") as f:
                email_cfg = json.load(f)
                if "smtp_host" in email_cfg: c["SMTP_HOST"] = email_cfg["smtp_host"]
                if "smtp_port" in email_cfg: c["SMTP_PORT"] = str(email_cfg["smtp_port"])
                if "smtp_user" in email_cfg: c["SMTP_USER"] = email_cfg["smtp_user"]
                
                # sender -> EMAIL_FROM
                if "sender" in email_cfg: 
                    c["EMAIL_FROM"] = email_cfg["sender"]
                elif "smtp_user" in email_cfg:
                    c["EMAIL_FROM"] = email_cfg["smtp_user"]
                
                # receivers -> EMAIL_TO
                if "receivers" in email_cfg:
                    receivers = email_cfg["receivers"]
                    if isinstance(receivers, list):
                        c["EMAIL_TO"] = ",".join(receivers)
                    else:
                        c["EMAIL_TO"] = str(receivers)
        except Exception as e:
            print(f"[ERROR] 이메일 설정 파일(email.json) 파싱 실패: {e}", file=sys.stderr)

    # 환경변수가 명시적으로 지정된 경우 최우선 적용 (기존 환경변수 동작 보장)
    for env_k, env_v in os.environ.items():
        if env_v.strip() != "":
            if env_k in {"SMTP_HOST", "SMTP_PORT", "SMTP_USER", "EMAIL_FROM", "EMAIL_TO", "GMAIL_APP_PASSWORD"}:
                c[env_k] = env_v.strip()

    # defaults
    c.setdefault("SMTP_PORT","587")
    c.setdefault("EMAIL_FROM", c.get("SMTP_USER","stock-alert@example.com"))
    c.setdefault("EMAIL_TO", c.get("SMTP_USER","root@localhost"))
    c.setdefault("TZ","Asia/Seoul")
    c.setdefault("DAILY_DEDUP","true")
    c.setdefault("ALERT_ON_CROSSDOWN_ONLY","false")
    c.setdefault("ALERT_ON_CROSSUP_ONLY","false")

    # Slack
    c.setdefault("SLACK_USERNAME","Stock-Alert-Bot")
    # Rate-limit (Hardcoded)
    c["ALERT_RATE_LIMIT_PER_TICKER_PER_DAY"] = 2
    c["ALERT_MIN_INTERVAL_MINUTES"] = 60
    c["ALERT_GLOBAL_DAILY_CAP"] = 100

    # Price source
    c.setdefault("INFO_TYPE", "info")

    # History mode (K3: auto)
    # HISTORY_MODE in {"auto","on","off"}
    c.setdefault("HISTORY_MODE", "auto")

    c.setdefault("UPDATE_THRESHOLD_DOWN_PERCENT", "10")
    c.setdefault("UPDATE_THRESHOLD_UP_PERCENT", "10")
    
    # types
    c["SMTP_PORT"]=int(c["SMTP_PORT"])
    c["DAILY_DEDUP"]=c["DAILY_DEDUP"].lower()=="true"
    c["ALERT_ON_CROSSDOWN_ONLY"]=c["ALERT_ON_CROSSDOWN_ONLY"].lower()=="true"
    c["ALERT_ON_CROSSUP_ONLY"]=c["ALERT_ON_CROSSUP_ONLY"].lower()=="true"
    c["UPDATE_THRESHOLD_DOWN_PERCENT"]=float(c["UPDATE_THRESHOLD_DOWN_PERCENT"])
    c["UPDATE_THRESHOLD_UP_PERCENT"]=float(c["UPDATE_THRESHOLD_UP_PERCENT"])
    
    c["INFO_TYPE"]=c["INFO_TYPE"].lower().strip()
    if c["INFO_TYPE"] not in {"fast_info","info"}:
        c["INFO_TYPE"] = "info"

    hm = c["HISTORY_MODE"].lower().strip()
    if hm not in {"auto","on","off"}:
        hm = "auto"
    # Resolve auto -> disabled on CI, enabled otherwise
    if hm == "auto":
        c["HISTORY_ENABLE"] = (not _is_ci_like_env())
    elif hm == "on":
        c["HISTORY_ENABLE"] = True
    else:
        c["HISTORY_ENABLE"] = False

    return c

# ---------- Stocks / State / History ----------
def parse_float_or_none(s:str):
    s=s.strip()
    if not s: return None
    try: v=float(s)
    except: return None
    # nan/inf 는 임계값으로 쓸 수 없다 (비교가 항상 거짓/참이 되어 알림이 오동작)
    return v if math.isfinite(v) else None

def split_stock_line(line: str):
    """stock.txt 한 줄을 6개 필드(loc,name,ticker,down,up,desc)로 나눈다.
    설명(6번째 필드)에 쉼표가 들어 있어도 잘리지 않도록 나머지를 모두 설명으로 합친다."""
    parts=[p.strip() for p in line.split(",")]
    while len(parts)<6: parts.append("")
    return parts[:5]+[", ".join(parts[5:]).strip()]

_NUM_RE = re.compile(r"^\d+(\.\d+)?$")

def validate_stocks(path: Path):
    """stock.txt 형식 검사. 반환: [(줄번호, "error"|"warn", 메시지), ...]
    (대시보드 에디터의 docs/assets/stocktxt.js validate() 와 같은 규칙)"""
    problems=[]; seen={}
    for no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line=raw.strip()
        if not line or line.startswith("#"): continue
        n_fields=len(line.split(","))
        if n_fields<5:
            problems.append((no,"error",f"필드가 {n_fields}개뿐입니다 (도메인, 종목명, 티커, 하락, 상승, 설명)")); continue
        loc,name,ticker,down_s,up_s,_desc=split_stock_line(line)
        if not ticker: problems.append((no,"error","티커가 비어 있습니다"))
        if not name: problems.append((no,"error","종목명이 비어 있습니다"))
        if not loc: problems.append((no,"warn","도메인이 비어 있습니다"))
        vals={}
        for label,v in (("하락(매수)",down_s),("상승(매도)",up_s)):
            if not v: vals[label]=None; continue
            if not _NUM_RE.match(v):
                problems.append((no,"error",f"{label} 값 '{v}' 이(가) 숫자가 아닙니다 (천단위 쉼표·통화기호 금지)")); vals[label]=None; continue
            vals[label]=float(v)
            if vals[label]<=0: problems.append((no,"error",f"{label} 값은 0보다 커야 합니다"))
        dn,up=vals["하락(매수)"],vals["상승(매도)"]
        if not down_s and not up_s:
            problems.append((no,"warn","하락/상승 값이 모두 비어 있어 감시 대상에서 제외됩니다"))
        if dn is not None and up is not None and dn>=up:
            problems.append((no,"error",f"하락(매수) {down_s} 이(가) 상승(매도) {up_s} 보다 작아야 합니다"))
        if n_fields>6:
            problems.append((no,"warn","쉼표가 6개 필드보다 많습니다 — 설명의 쉼표는 괜찮지만 숫자의 천단위 쉼표인지 확인하세요"))
        if ticker:
            if ticker in seen: problems.append((no,"error",f"티커 {ticker} 중복 ({seen[ticker]}번째 줄)"))
            else: seen[ticker]=no
    return problems

def load_stocks(path:Path):
    items=[]
    with path.open(encoding="utf-8") as f:
        for raw in f:
            line=raw.strip()
            if not line or line.startswith("#"): continue
            loc,name,ticker,down_str,up_str,desc = split_stock_line(line)
            down=parse_float_or_none(down_str); up=parse_float_or_none(up_str)
            if not ticker or (down is None and up is None): continue
            items.append({"loc":loc,"name":name,"ticker":ticker,"down":down,"up":up,"desc":desc})
    return items

def load_state():
    default = {
        "last_alert_date":{}, "last_price":{},
        "alert_counters":{"date":None,"per":{}},
        "last_alert_ts":{},
        "global_counter":{"date":None,"count":0}
    }
    if STATE_PATH.exists():
        try:
            loaded = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("state root must be an object")
            # 이전 버전의 state 또는 빈({}) 캐시도 안전하게 마이그레이션한다.
            for key, value in default.items():
                loaded.setdefault(key, copy.deepcopy(value))
            loaded["alert_counters"].setdefault("date", None)
            loaded["alert_counters"].setdefault("per", {})
            loaded["global_counter"].setdefault("date", None)
            loaded["global_counter"].setdefault("count", 0)
            return loaded
        except: pass
    return default

def save_state(st): STATE_PATH.write_text(json.dumps(st,ensure_ascii=False),encoding="utf-8")



def next_threshold(kind: str, threshold: float, price: float, pct: float) -> float:
    """알림 발송 후의 다음 임계값.

    기본은 현재 임계값의 ±pct% 이다. 다만 가격이 임계값을 크게 뛰어넘어(갭 하락/급등)
    그렇게 계산한 새 임계값마저 이미 돌파된 상태라면, 매일 같은 알림이 반복되므로
    현재가를 기준으로 ±pct% 를 적용한다.
    """
    if kind == "down":
        new = threshold * (1.0 - pct / 100.0)
        if price <= new:
            new = price * (1.0 - pct / 100.0)
    else:
        new = threshold * (1.0 + pct / 100.0)
        if price >= new:
            new = price * (1.0 + pct / 100.0)
    return round(new, 2)

def _same_price(a, b) -> bool:
    return a is not None and b is not None and abs(a - b) < 0.005

def update_stock_file(path: Path, updates: dict):
    """
    Updates the stock.txt file with new threshold values.
    updates: { ticker: { 'down': float, 'up': float, 'down_old': float, 'up_old': float } }

    '<kind>_old' 가 주어지면 파일의 현재 값이 그 값과 같을 때만 바꾼다(compare-and-set).
    알림 판정 이후 사용자가 대시보드 에디터에서 같은 종목의 임계값을 직접 고쳤다면
    사용자의 값을 덮어쓰지 않기 위함이다.
    반환: 실제로 값이 바뀐 [(ticker, kind, old_str, new_str), ...]
    """
    applied = []
    if not updates:
        return applied
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                new_lines.append(line)
                continue

            # Use comma-separated logic
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                ticker = parts[2]
                if ticker in updates:
                    upd = updates[ticker]
                    # loc, name, ticker, down, up, desc
                    while len(parts) < 6: parts.append("")
                    changed = False
                    for kind, idx in (("down", 3), ("up", 4)):
                        new = upd.get(kind)
                        if new is None:
                            continue
                        expect = upd.get(kind + "_old")
                        current = parse_float_or_none(parts[idx])
                        if _same_price(current, new):
                            continue   # 이미 반영됨
                        if expect is not None and not _same_price(current, expect):
                            print(f"{LOG_PREFIX}{ticker} {kind}: stock.txt 값({parts[idx] or '빈값'})이 "
                                  f"알림 당시({expect:g})와 달라 자동 조정을 건너뜁니다 (사용자 수정 우선)")
                            continue
                        new_str = f"{new:.2f}"
                        if parts[idx] != new_str:
                            applied.append((ticker, kind, parts[idx], new_str))
                            parts[idx] = new_str
                            changed = True
                    if changed:
                        # Reconstruct line. Use ", " for readability as in the example.
                        line = ", ".join(parts)
            new_lines.append(line)

        if applied:
            path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        print(f"{LOG_PREFIX}stock.txt 임계값 업데이트 완료: {[f'{t}|{k} {o}->{n}' for t, k, o, n in applied]}")
    except Exception as e:
        print(f"{LOG_PREFIX}파일 업데이트 중 오류 발생: {e}", file=sys.stderr)
    return applied

# ---------- Pending threshold updates (GitHub Actions push 용) ----------
# 워크플로는 이 파일을 최신 origin/main 의 stock.txt 에 다시 적용(--apply-updates)해 push 한다.
# 실행 도중 사용자가 에디터로 stock.txt 를 커밋해도 rebase 충돌 없이 반영하기 위함이다.
def pending_updates_path():
    p = os.getenv("STOCK_ALERT_PENDING_UPDATES", "").strip()
    return Path(p) if p else None

def load_pending_updates(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_pending_updates(path, updates: dict):
    """아직 push 되지 못한 이전 실행분이 있으면 합친다 (최초의 old, 최신의 new 유지)."""
    merged = load_pending_updates(path)
    for tkr, upd in updates.items():
        cur = merged.setdefault(tkr, {})
        for kind in ("down", "up"):
            if upd.get(kind) is None:
                continue
            cur[kind] = upd[kind]
            cur.setdefault(kind + "_old", upd.get(kind + "_old"))
    Path(path).write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")

def apply_pending_updates(stocks_path=None, pending_path=None) -> int:
    """--apply-updates: 보류 중인 임계값 조정을 stock.txt 에 적용한다. 반환: 바뀐 값의 수."""
    pending_path = pending_path or pending_updates_path()
    if not pending_path or not Path(pending_path).exists():
        print(LOG_PREFIX + "보류 중인 임계값 조정 없음")
        return 0
    return len(update_stock_file(Path(stocks_path or STOCKS_PATH), load_pending_updates(pending_path)))

def load_history(cfg):
    if not cfg.get("HISTORY_ENABLE", True):
        return []
    if HISTORY_PATH.exists():
        try: return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except: pass
    return []

def append_history(cfg, events):
    if not cfg.get("HISTORY_ENABLE", True):
        return
    hist = load_history(cfg)
    hist.extend(events)
    if len(hist)>5000: hist=hist[-5000:]
    HISTORY_PATH.write_text(json.dumps(hist,ensure_ascii=False),encoding="utf-8")

# ---------- Time / Window ----------
def now_tz(tzname:str):
    return datetime.datetime.now(pytz.timezone(tzname))



# ---------- Price fetch (requested logic) ----------
def fetch_price(ticker: str, info_type: str = "info"):
    t = yf.Ticker(ticker)

    fast_price = None
    info_price = None

    # fast_info
    try:
        fast_price = t.fast_info.last_price
    except Exception:
        fast_price = None

    # info
    try:
        info_data = t.info
        info_price = info_data.get("regularMarketPrice")
    except Exception:
        info_price = None

    # 선택 우선순위
    if info_type == "fast_info":
        primary, secondary = fast_price, info_price
    else:  # default "info"
        primary, secondary = info_price, fast_price

    price = primary if primary is not None else secondary

    # 최종 폴백: 1분봉 Close
    if price is None:
        try:
            hist = t.history(period="1d", interval="1m")
            if not hist.empty:
                price = float(hist["Close"].iloc[-1])
        except Exception:
            price = None

    return price

# ---------- Email / Slack ----------
def send_email(cfg, subj, body, subtype="plain"):
    to_addrs = [x.strip() for x in cfg["EMAIL_TO"].split(",") if x.strip()]
    msg=MIMEText(body, subtype, _charset="utf-8")
    msg["Subject"]=subj; msg["From"]=cfg["EMAIL_FROM"]; msg["To"]=", ".join(to_addrs)
    ctx=ssl.create_default_context()
    with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=20) as s:
        s.ehlo(); s.starttls(context=ctx); s.login(cfg["SMTP_USER"], cfg["GMAIL_APP_PASSWORD"])
        s.sendmail(cfg["EMAIL_FROM"], to_addrs, msg.as_string())


def report_email_failure_to_github(cfg, subj, error):
    """이메일(Gmail SMTP) 전송 실패를 GitHub 이슈로 등록한다.

    - GITHUB_TOKEN(또는 GH_TOKEN) 이 없으면 조용히 건너뛴다(로컬 실행 등).
    - 동일 라벨(email-failure)의 '열린' 이슈가 이미 있으면 새 이슈 대신 댓글을
      추가하여 매시간 실행 시 이슈가 중복 생성되는 것을 방지한다.
    - 이 함수는 어떤 예외도 밖으로 던지지 않는다(원래의 발송 실패 처리를 방해하지 않기 위함).
    반환값: 이슈/댓글 등록 성공 여부(bool).
    """
    try:
        token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        if not token:
            print(LOG_PREFIX + "GITHUB_TOKEN 미설정 — GitHub 이슈 등록을 건너뜁니다.", file=sys.stderr)
            return False
        repo = os.getenv("GITHUB_REPOSITORY") or GITHUB_URL.split("github.com/", 1)[-1]
        api = f"{GITHUB_API}/repos/{repo}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        tz = cfg.get("TZ", "Asia/Seoul")
        now = datetime.datetime.now(pytz.timezone(tz))
        ts_str = now.strftime("%Y-%m-%d %H:%M:%S %Z")
        run_url = ""
        run_id = os.getenv("GITHUB_RUN_ID")
        if run_id:
            run_url = f"{GITHUB_URL}/actions/runs/{run_id}"

        body = (
            "## 📧 이메일(Gmail SMTP) 전송 실패\n\n"
            "주식 알림 이메일 발송이 실패했습니다. Gmail 앱 비밀번호"
            "(`GMAIL_APP_PASSWORD`) 또는 SMTP 설정을 확인해 주세요.\n\n"
            "| 항목 | 값 |\n| --- | --- |\n"
            f"| 발생 시각 | {ts_str} |\n"
            f"| 메일 제목 | {subj} |\n"
            f"| SMTP 호스트 | {cfg.get('SMTP_HOST', '?')} |\n"
            f"| SMTP 사용자 | {cfg.get('SMTP_USER', '?')} |\n"
            f"| 수신자 | {cfg.get('EMAIL_TO', '?')} |\n"
            f"| 오류 메시지 | `{error}` |\n"
            + (f"| 워크플로 실행 | {run_url} |\n" if run_url else "")
            + "\n### 점검 체크리스트\n"
            "- [ ] GitHub `Settings → Secrets and variables → Actions` 에 "
            "`GMAIL_APP_PASSWORD` 시크릿이 등록되어 있는가\n"
            "- [ ] Gmail 앱 비밀번호가 만료/폐기되지 않았는가 (2단계 인증 후 앱 비밀번호 재발급)\n"
            "- [ ] `data/email.json` 의 `smtp_host`/`smtp_port`/`smtp_user` 값이 올바른가\n"
            "- [ ] Gmail 측 비정상 로그인 차단 여부\n"
        )
        title = f"[Stock Alert] 이메일 전송 실패 — {now.strftime('%Y-%m-%d')}"

        # 중복 방지: 동일 라벨의 열린 이슈가 있으면 댓글로 이어붙인다.
        existing = None
        try:
            r = requests.get(f"{api}/issues", headers=headers,
                             params={"state": "open", "labels": EMAIL_FAIL_LABEL, "per_page": 20},
                             timeout=15)
            if r.ok:
                for it in r.json():
                    if "pull_request" in it:   # PR 제외
                        continue
                    existing = it
                    break
        except Exception:
            existing = None

        if existing:
            num = existing["number"]
            cr = requests.post(f"{api}/issues/{num}/comments", headers=headers,
                               json={"body": "🔁 이메일 전송이 다시 실패했습니다.\n\n" + body},
                               timeout=15)
            if cr.ok:
                print(LOG_PREFIX + f"기존 이슈 #{num} 에 실패 내역을 댓글로 추가했습니다.", file=sys.stderr)
                return True
            print(LOG_PREFIX + f"이슈 댓글 등록 실패(HTTP {cr.status_code}) — 새 이슈 생성 시도",
                  file=sys.stderr)

        payload = {"title": title, "body": body, "labels": [EMAIL_FAIL_LABEL]}
        cr = requests.post(f"{api}/issues", headers=headers, json=payload, timeout=15)
        if not cr.ok and cr.status_code == 422:
            # 라벨 문제 등으로 실패하면 라벨 없이 재시도
            cr = requests.post(f"{api}/issues", headers=headers,
                               json={"title": title, "body": body}, timeout=15)
        if cr.ok:
            print(LOG_PREFIX + f"GitHub 이슈 등록 완료: #{cr.json().get('number')}", file=sys.stderr)
            return True
        print(LOG_PREFIX + f"GitHub 이슈 등록 실패: HTTP {cr.status_code} {cr.text[:200]}",
              file=sys.stderr)
        return False
    except Exception as e:
        print(LOG_PREFIX + f"GitHub 이슈 등록 중 예외(무시): {e}", file=sys.stderr)
        return False


def send_email_or_report(cfg, subj, body, subtype="plain"):
    """이메일을 발송하되, 실패하면 GitHub 이슈로 장애를 기록한 뒤 예외를 그대로 올린다."""
    try:
        send_email(cfg, subj, body, subtype=subtype)
    except Exception as e:
        report_email_failure_to_github(cfg, subj, e)
        raise

def validate_email_config(cfg):
    """알림을 놓치기 전에 필수 SMTP 설정 오류를 명확하게 실패시킨다."""
    required = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "GMAIL_APP_PASSWORD", "EMAIL_FROM", "EMAIL_TO")
    missing = [key for key in required if not cfg.get(key)]
    if missing:
        raise RuntimeError(
            "이메일 필수 설정 누락: " + ", ".join(missing)
            + " (GitHub Actions의 GMAIL_APP_PASSWORD secret과 data/email.json을 확인하세요)"
        )

def generate_html_body(cfg, ts_str, down_breaches, up_breaches, errors, rate_limited_notes):
    """
    Generates a premium HTML body for the stock alert email.
    """
    # CSS Styles
    styles = """
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; line-height: 1.6; color: #333; background-color: #f4f7f9; margin: 0; padding: 0; }
        .container { max-width: 600px; margin: 20px auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 10px rgba(0,0,0,0.05); }
        .header { background: #2c3e50; color: #ffffff; padding: 25px; text-align: center; }
        .header h1 { margin: 0; font-size: 24px; font-weight: 600; letter-spacing: 1px; }
        .header p { margin: 5px 0 0; opacity: 0.8; font-size: 14px; }
        .content { padding: 30px; }
        .section-title { font-size: 18px; font-weight: bold; margin-bottom: 15px; padding-bottom: 5px; border-bottom: 2px solid #eee; }
        .down-title { color: #3498db; border-color: #3498db; }
        .up-title { color: #e74c3c; border-color: #e74c3c; }
        .alert-card { background: #fdfdfd; border: 1px solid #eee; border-radius: 6px; padding: 15px; margin-bottom: 12px; }
        .ticker { font-weight: bold; font-size: 16px; color: #2c3e50; }
        .price-info { margin-top: 5px; font-size: 15px; }
        .price-value { font-family: 'Courier New', Courier, monospace; font-weight: bold; }
        .buy-value { color: #2563eb; font-weight: bold; }
        .sell-value { color: #dc2626; font-weight: bold; }
        .footer { background: #f9f9f9; padding: 20px; text-align: center; font-size: 12px; color: #777; border-top: 1px solid #eee; }
        .footer a { color: #3498db; text-decoration: none; }
        .error-section { background: #fff5f5; border-left: 4px solid #fc8181; padding: 10px 15px; margin-top: 20px; border-radius: 0 4px 4px 0; }
        .error-title { color: #c53030; font-weight: bold; font-size: 14px; margin-bottom: 5px; }
        .error-item { font-size: 13px; color: #742a2a; margin: 2px 0; }
        .note-section { background: #fffaf0; border-left: 4px solid #f6ad55; padding: 10px 15px; margin-top: 15px; border-radius: 0 4px 4px 0; }
        .note-title { color: #9c4221; font-weight: bold; font-size: 14px; margin-bottom: 5px; }
        .note-item { font-size: 13px; color: #7b341e; margin: 2px 0; }
    </style>
    """

    # Build Sections
    down_html = ""
    down_pct = cfg.get("UPDATE_THRESHOLD_DOWN_PERCENT", 10)
    if down_breaches:
        down_html = '<div class="section-title down-title">📉 하락 목표 도달 (매수)</div>'
        # Group by domain
        down_by_domain = {}
        for loc, n, t, p, th, nth, desc in down_breaches:
            down_by_domain.setdefault(_esc(loc), []).append((_esc(n), _esc(t), p, th, nth, _esc(desc)))
            
        for domain, items in down_by_domain.items():
            down_html += f'<div style="font-weight: bold; margin-top: 15px; margin-bottom: 8px; color: #2c3e50; font-size: 15px; border-left: 3px solid #3498db; padding-left: 8px;">📂 {domain}</div>'
            for n, t, p, th, nth, desc in items:
                desc_div = f'<div class="description" style="font-size: 13px; color: #666; margin-top: 4px; margin-bottom: 8px;"><strong>설명:</strong> {desc}</div>' if desc else ''
                down_html += f"""
                <div class="alert-card" style="margin-left: 10px;">
                    <div class="ticker">{n} <span style="color:#7f8c8d; font-weight:normal;">({t})</span></div>
                    {desc_div}
                    <div class="price-info">
                        현재가 <span class="price-value buy-value" style="color:#2563eb;">{p:.2f}</span>
                        ≤ 매수 목표 <span class="price-value buy-value" style="color:#2563eb;">{th:.2f}</span>
                        (다음 매수 목표로 자동 하향: <span class="price-value buy-value" style="color:#2563eb;">{nth:.2f}</span>)
                    </div>
                </div>
                """

    up_pct = cfg.get("UPDATE_THRESHOLD_UP_PERCENT", 10)
    up_html = ""
    if up_breaches:
        up_html = '<div class="section-title up-title">📈 상승 목표 도달 (매도)</div>'
        # Group by domain
        up_by_domain = {}
        for loc, n, t, p, th, nth, desc in up_breaches:
            up_by_domain.setdefault(_esc(loc), []).append((_esc(n), _esc(t), p, th, nth, _esc(desc)))
            
        for domain, items in up_by_domain.items():
            up_html += f'<div style="font-weight: bold; margin-top: 15px; margin-bottom: 8px; color: #2c3e50; font-size: 15px; border-left: 3px solid #e74c3c; padding-left: 8px;">📂 {domain}</div>'
            for n, t, p, th, nth, desc in items:
                desc_div = f'<div class="description" style="font-size: 13px; color: #666; margin-top: 4px; margin-bottom: 8px;"><strong>설명:</strong> {desc}</div>' if desc else ''
                up_html += f"""
                <div class="alert-card" style="margin-left: 10px;">
                    <div class="ticker">{n} <span style="color:#7f8c8d; font-weight:normal;">({t})</span></div>
                    {desc_div}
                    <div class="price-info">
                        현재가 <span class="price-value sell-value" style="color:#dc2626;">{p:.2f}</span>
                        ≥ 매도 목표 <span class="price-value sell-value" style="color:#dc2626;">{th:.2f}</span>
                        (다음 매도 목표로 자동 상향: <span class="price-value sell-value" style="color:#dc2626;">{nth:.2f}</span>)
                    </div>
                </div>
                """

    error_html = ""
    if errors:
        items = "".join([f'<div class="error-item">• {_esc(str(e))}</div>' for e in errors])
        error_html = f'<div class="error-section"><div class="error-title">⚠️ 조회 오류</div>{items}</div>'

    note_html = ""
    if rate_limited_notes:
        items = "".join([f'<div class="note-item">• {_esc(str(x))}</div>' for x in rate_limited_notes])
        note_html = f'<div class="note-section"><div class="note-title">ℹ️ 생략된 알림 (Rate-limit)</div>{items}</div>'

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        {styles}
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Stock Alert</h1>
                <p>{ts_str}</p>
            </div>
            <div class="content">
                {down_html}
                {up_html}
                {note_html}
                {error_html}
            </div>
            <div class="footer">
                📊 <a href="{HOMEPAGE_URL}">대시보드 홈페이지 바로가기</a>
                &nbsp;·&nbsp;
                💻 <a href="{GITHUB_URL}">GitHub 저장소</a><br>
                발송원: Stock Alert Bot · 본 메일은 설정된 임계치 도달 시 자동으로 발송됩니다.
            </div>
        </div>
    </body>
    </html>
    """
    return html

def _test_mode_enabled() -> bool:
    """--test 인자 또는 STOCK_ALERT_TEST 환경변수(true/1/yes)로 테스트 모드 활성화."""
    if "--test" in sys.argv:
        return True
    return os.getenv("STOCK_ALERT_TEST", "").strip().lower() in {"1", "true", "yes", "y", "on"}

def send_test_email(cfg, ts_str):
    """임계치 돌파 여부와 무관하게 샘플 알림 메일을 1회 강제 발송(설정 점검용)."""
    missing = [k for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "GMAIL_APP_PASSWORD", "EMAIL_TO") if not cfg.get(k)]
    if missing:
        print(LOG_PREFIX + f"[TEST] 발송 불가 — 누락된 설정: {', '.join(missing)} "
              f"(GMAIL_APP_PASSWORD 는 GitHub Actions 시크릿/환경변수로 주입되어야 합니다)", file=sys.stderr)
        sys.exit(1)

    # 예시(샘플) 데이터 — (loc, name, ticker, price, threshold, new_threshold, desc)
    down_breaches = [
        ("AI", "샘플 종목 (하한 테스트)", "SAMPLE.DN", 95.0, 100.0, 90.0,
         "이 항목은 테스트 메일용 예시 데이터입니다."),
    ]
    up_breaches = [
        ("IT", "샘플 종목 (상한 테스트)", "SAMPLE.UP", 210.0, 200.0, 220.0,
         "이 항목은 테스트 메일용 예시 데이터입니다."),
    ]
    notes = ["✅ 이 메일은 이메일 설정 점검용 테스트 발송입니다. 실제 임계치 돌파가 아닙니다."]

    body = generate_html_body(cfg, ts_str, down_breaches, up_breaches, [], notes)
    to = cfg["EMAIL_TO"]
    print(LOG_PREFIX + f"[TEST] 테스트 메일 발송 시도 → {to}")
    send_email_or_report(cfg, "[Stock Alert] ✅ 테스트 메일 (이메일 설정 점검용)", body, subtype="html")
    print(LOG_PREFIX + "[TEST] 테스트 메일 발송 완료")

def slack_blocks_header(ts_str):
    return [
        {"type":"header","text":{"type":"plain_text","text":"📈 Stock Alert","emoji":True}},
        {"type":"context","elements":[{"type":"mrkdwn","text":f"*시각:* {ts_str}"}]}
    ]

def slack_blocks_section(title, rows):
    blocks=[]
    if rows:
        blocks.append({"type":"section","text":{"type":"mrkdwn","text":f"*{title}*"}})
        desc = "\n".join(rows)
        blocks.append({"type":"section","text":{"type":"mrkdwn","text":desc}})
    return blocks

def post_slack(url, username, icon_emoji, blocks):
    payload={"username":username, "icon_emoji":icon_emoji, "blocks":blocks}
    r=requests.post(url, json=payload, timeout=10)
    if r.status_code!=200:
        print(LOG_PREFIX+f"Slack 전송 실패: {r.status_code} {r.text}", file=sys.stderr)



def send_slack_alert(cfg, ts_str, down_breaches, up_breaches, errors, rate_limited_notes):
    """Slack Webhook 이 설정되어 있으면 임계 도달 알림을 전송한다."""
    url = cfg.get("SLACK_WEBHOOK_URL")
    if not url:
        return
    blocks = slack_blocks_header(ts_str)

    # Group down breaches by domain
    down_by_domain = {}
    for loc, n, t, p, th, nth, desc in down_breaches:
        down_by_domain.setdefault(loc, []).append((n, t, p, th, nth, desc))

    # Group up breaches by domain
    up_by_domain = {}
    for loc, n, t, p, th, nth, desc in up_breaches:
        up_by_domain.setdefault(loc, []).append((n, t, p, th, nth, desc))


    # Add down breaches to blocks
    if down_breaches:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*📉 하한 돌파 (현재가 ≤ 하한)*"}})
        for domain, items in down_by_domain.items():
            domain_rows = []
            for n, t, p, th, nth, desc in items:
                item_str = f"- *{n}* `{t}` ({desc}): 현재가 `{p:.2f}` ≤ 하한가 `{th:.2f}` (자동 하향:`{nth:.2f}`)" if desc else f"- *{n}* `{t}`: 현재가 `{p:.2f}` ≤ 하한가 `{th:.2f}` (자동 하향:`{nth:.2f}`)"
                domain_rows.append(item_str)
            blocks += slack_blocks_section(f"📂 {domain}", domain_rows)

    # Add up breaches to blocks
    if up_breaches:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*📈 상한 돌파 (현재가 ≥ 상한)*"}})
        for domain, items in up_by_domain.items():
            domain_rows = []
            for n, t, p, th, nth, desc in items:
                item_str = f"- *{n}* `{t}` ({desc}): 현재가 `{p:.2f}` ≥ 상한가 `{th:.2f}` (자동 상향:`{nth:.2f}`)" if desc else f"- *{n}* `{t}`: 현재가 `{p:.2f}` ≥ 상한가 `{th:.2f}` (자동 상향:`{nth:.2f}`)"
                domain_rows.append(item_str)
            blocks += slack_blocks_section(f"📂 {domain}", domain_rows)

    if errors or rate_limited_notes:
        blocks.append({"type":"divider"})
        if errors:
            blocks += slack_blocks_section("_(참고) 조회 오류_", [f"- {e}" for e in errors])
        if rate_limited_notes:
            blocks += slack_blocks_section("_(참고) rate-limit 생략_", [f"- {x}" for x in rate_limited_notes])
    post_slack(url, cfg.get("SLACK_USERNAME","Stock-Alert-Bot"), cfg.get("SLACK_ICON_EMOJI",":bar_chart:"), blocks)

# ---------- Rate-limit ----------
def rl_reset_if_new_day(state, today):
    if state["alert_counters"].get("date") != today:
        state["alert_counters"] = {"date": today, "per": {}}
    if state["global_counter"].get("date") != today:
        state["global_counter"] = {"date": today, "count": 0}

def rl_key(ticker, kind):  # kind in {"down","up"}
    return f"{ticker}|{kind}"

def rl_can_send(cfg, state, tz, ticker, kind, now_dt):
    k = rl_key(ticker, kind)
    if state["global_counter"]["count"] >= cfg["ALERT_GLOBAL_DAILY_CAP"]:
        return (False, "global_cap_reached")
    per = state["alert_counters"]["per"].get(k, 0)
    if per >= cfg["ALERT_RATE_LIMIT_PER_TICKER_PER_DAY"]:
        return (False, "per_ticker_daily_cap")
    last_ts_str = state["last_alert_ts"].get(k)
    if last_ts_str:
        try:
            last_dt = datetime.datetime.fromisoformat(last_ts_str)
        except Exception:
            last_dt = None
        if last_dt is not None:
            delta = now_dt - last_dt
            mins = delta.total_seconds()/60.0
            if mins < cfg["ALERT_MIN_INTERVAL_MINUTES"]:
                return (False, "min_interval_violation")
    return (True, "")

def rl_commit(state, ticker, kind, now_dt):
    k = rl_key(ticker, kind)
    cur = state["alert_counters"]["per"].get(k, 0)
    state["alert_counters"]["per"][k] = cur + 1
    state["global_counter"]["count"] = state["global_counter"].get("count", 0) + 1
    state["last_alert_ts"][k] = now_dt.isoformat()

# ---------- Main ----------
def main():
    if "--validate" in sys.argv:
        problems = validate_stocks(STOCKS_PATH)
        for no, level, msg in problems:
            print(f"{STOCKS_PATH.name}:{no}: {'오류' if level=='error' else '경고'}: {msg}")
        n_err = sum(1 for _, level, _ in problems if level == "error")
        print(f"{LOG_PREFIX}stock.txt 검사 완료 — 오류 {n_err}건, 경고 {len(problems)-n_err}건")
        if n_err: sys.exit(1)
        return
    if "--apply-updates" in sys.argv:
        apply_pending_updates()
        return

    cfg = load_config(CONFIG_PATH)
    validate_email_config(cfg)
    info_type = cfg.get("INFO_TYPE", "info").lower()

    ts = now_tz(cfg["TZ"]); today=ts.strftime("%Y-%m-%d"); ts_str=ts.strftime("%Y-%m-%d %H:%M:%S %Z")

    # 테스트 모드: 시세 조회/상태 변경 없이 샘플 알림 메일만 1회 발송 후 종료
    if _test_mode_enabled():
        send_test_email(cfg, ts_str)
        return

    # 형식이 잘못된 줄은 조용히 건너뛰지 않고 로그에 남긴다 (에디터로 직접 수정한 뒤의 오타 추적용)
    try:
        for no, level, msg in validate_stocks(STOCKS_PATH):
            print(f"{LOG_PREFIX}stock.txt:{no}: {'오류' if level=='error' else '경고'}: {msg}", file=sys.stderr)
    except Exception as e:
        print(f"{LOG_PREFIX}stock.txt 검사 실패(무시): {e}", file=sys.stderr)

    stocks=load_stocks(STOCKS_PATH)
    state = load_state()

    rl_reset_if_new_day(state, today)
    # 알림 판정 상태는 메일 발송 성공 전까지 임시 복사본에만 기록한다. SMTP 실패 시
    # 임계값/중복제거 상태를 소비하지 않아 다음 실행에서 동일 알림을 재시도할 수 있다.
    pending_state = copy.deepcopy(state)

    down_breaches=[]; up_breaches=[]; errors=[]; new_events=[]
    rate_limited_notes=[]
    updates = {} # {ticker: {'down': val, 'up': val}}

    for s in stocks:
        tkr=s["ticker"]; dth=s["down"]; uth=s["up"]
        try:
            price=fetch_price(tkr, info_type)
            if price is None:
                errors.append(f"{tkr}: 가격 조회 실패"); continue
            last=state["last_price"].get(tkr)

            if dth is not None:
                crossed=(last is not None and last>dth and price<=dth)
                alert=False
                if price<=dth:
                    if cfg["ALERT_ON_CROSSDOWN_ONLY"]: alert=crossed
                    else:
                        if cfg["DAILY_DEDUP"]:
                            last_day=state["last_alert_date"].get(f"{tkr}|down")
                            alert=(last_day!=today) or crossed
                        else: alert=True
                if alert:
                    can, why = rl_can_send(cfg, pending_state, cfg["TZ"], tkr, "down", ts)
                    if can:
                        # [Mission] Update threshold
                        new_val = next_threshold("down", dth, price, cfg["UPDATE_THRESHOLD_DOWN_PERCENT"])
                        down_breaches.append((s["loc"], s["name"], tkr, price, dth, new_val, s.get("desc", "")))
                        pending_state["last_alert_date"][f"{tkr}|down"]=today
                        rl_commit(pending_state, tkr, "down", ts)
                        new_events.append({"ts":ts_str,"dir":"down","name":s["name"],"ticker":tkr,"price":price,"threshold":dth})
                        
                        if tkr not in updates: updates[tkr] = {}
                        updates[tkr]['down'] = new_val
                        updates[tkr]['down_old'] = dth
                    else:
                        rate_limited_notes.append(f"{tkr}|down 제한({why})")

            if uth is not None:
                crossed=(last is not None and last<uth and price>=uth)
                alert=False
                if price>=uth:
                    if cfg["ALERT_ON_CROSSUP_ONLY"]: alert=crossed
                    else:
                        if cfg["DAILY_DEDUP"]:
                            last_day=state["last_alert_date"].get(f"{tkr}|up")
                            alert=(last_day!=today) or crossed
                        else: alert=True
                if alert:
                    can, why = rl_can_send(cfg, pending_state, cfg["TZ"], tkr, "up", ts)
                    if can:
                        # [Mission] Update threshold
                        new_val = next_threshold("up", uth, price, cfg["UPDATE_THRESHOLD_UP_PERCENT"])
                        up_breaches.append((s["loc"], s["name"], tkr, price, uth, new_val, s.get("desc", "")))
                        pending_state["last_alert_date"][f"{tkr}|up"]=today
                        rl_commit(pending_state, tkr, "up", ts)
                        new_events.append({"ts":ts_str,"dir":"up","name":s["name"],"ticker":tkr,"price":price,"threshold":uth})
                        
                        if tkr not in updates: updates[tkr] = {}
                        updates[tkr]['up'] = new_val
                        updates[tkr]['up_old'] = uth
                    else:
                        rate_limited_notes.append(f"{tkr}|up 제한({why})")

            state["last_price"][tkr] = price
            pending_state["last_price"][tkr] = price

        except Exception as e:
            errors.append(f"{tkr}: {e}")

    if down_breaches or up_breaches:
        # Generate HTML Body
        html_body = generate_html_body(cfg, ts_str, down_breaches, up_breaches, errors, rate_limited_notes)
        
        try:
            subj_parts = []
            if down_breaches: subj_parts.append(f"매수 {len(down_breaches)}")
            if up_breaches: subj_parts.append(f"매도 {len(up_breaches)}")
            send_email_or_report(cfg, f"[Stock Alert] 임계 도달 종목 ({' · '.join(subj_parts)})", html_body, subtype="html")
        except Exception as e:
            # 실패를 성공(exit 0)으로 숨기지 않는다. 워크플로가 실패 알림을 표시하며,
            # 아래 임계값 갱신/상태 저장도 실행되지 않는다.
            # (send_email_or_report 내부에서 GitHub 이슈 등록을 이미 시도함)
            raise RuntimeError(f"임계 알림 메일 발송 실패: {e}") from e
        print(LOG_PREFIX+"메일 발송 완료")
        state = pending_state

        # 메일이 나간 즉시 임계값/상태를 먼저 확정한다. 이후 단계(Slack 등)가 실패해도
        # 임계값 조정이 누락되어 같은 알림 메일이 다시 나가는 일이 없도록 하기 위함이다.
        pend = pending_updates_path()
        if pend and updates:
            save_pending_updates(pend, updates)
        update_stock_file(STOCKS_PATH, updates)
        save_state(state)

        try:
            send_slack_alert(cfg, ts_str, down_breaches, up_breaches, errors, rate_limited_notes)
        except Exception as e:
            print(LOG_PREFIX+f"Slack 전송 중 오류(무시 — 메일은 발송됨): {e}", file=sys.stderr)
    else:
        note = []
        if rate_limited_notes: note.append("rate-limit 생략: "+", ".join(rate_limited_notes))
        if errors: note.append("오류: "+" | ".join(errors))
        if note: print(LOG_PREFIX+"; "+"; ".join(note), file=sys.stderr)

    if new_events: append_history(cfg, new_events)
    save_state(state)

if __name__=="__main__":
    try: main()
    except Exception:
        print(LOG_PREFIX+"오류 발생:\n"+traceback.format_exc(), file=sys.stderr)
        sys.exit(1)
