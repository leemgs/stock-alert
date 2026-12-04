#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dashboard Data Generator
========================
`data/stock.txt` 에 정의된 종목들의 과거 주가 이력(주봉, 최대 5년)과
현재 시세/기업 정보를 수집하여 정적 대시보드(`docs/`)가 읽을 수 있는
`docs/data/history.json` 파일을 생성합니다.

- 브라우저(정적 GitHub Pages)에서는 CORS 제한으로 Yahoo Finance API를
  직접 호출할 수 없기 때문에, GitHub Actions(Python + yfinance)에서
  본 스크립트를 주기적으로 실행하여 JSON 데이터를 미리 생성/커밋합니다.

출력 스키마 (docs/data/history.json):
{
  "generated_at": "2026-07-18T09:00:00+09:00",
  "period": "5y", "interval": "1wk",
  "domains": ["AI", "SW", ...],
  "tickers": {
    "<ticker>": {
      "name", "domain", "ticker", "currency", "desc",
      "down", "up",
      "current", "prev_close", "change_pct",
      "week52_high", "week52_low", "sector", "industry",
      "market_cap", "website",
      "news": [{"title","publisher","link","published"}, ...],  # 최근 뉴스
      "series": [["2021-07-05", 123.45], ...]   # [날짜, 종가(주봉)]
    }, ...
  },
  "errors": ["<ticker>: <reason>", ...]
}
"""
import os
import sys
import json
import math
import datetime
from pathlib import Path

import yfinance as yf
import pytz

BASE_DIR = Path(__file__).resolve().parent.parent
STOCKS_PATH = BASE_DIR / "data" / "stock.txt"
OUT_DIR = BASE_DIR / "docs" / "data"
OUT_PATH = OUT_DIR / "history.json"

PERIOD = os.getenv("DASHBOARD_PERIOD", "5y")
INTERVAL = os.getenv("DASHBOARD_INTERVAL", "1wk")
TZ = os.getenv("TZ", "Asia/Seoul")


def parse_float_or_none(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except Exception:
        return None
    return v if math.isfinite(v) else None


def load_stocks(path: Path):
    """multi_stock_alert.py 와 동일한 파싱 규칙."""
    items = []
    with path.open(encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            while len(parts) < 6:
                parts.append("")
            loc, name, ticker, down_str, up_str = parts[:5]
            desc = ", ".join(parts[5:]).strip()   # 설명 안의 쉼표 보존
            down = parse_float_or_none(down_str)
            up = parse_float_or_none(up_str)
            if not ticker or (down is None and up is None):
                continue
            items.append({
                "loc": loc, "name": name, "ticker": ticker,
                "down": down, "up": up, "desc": desc,
            })
    return items


def _clean(v):
    """NaN/inf 를 None 으로 정리."""
    if v is None:
        return None
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except Exception:
        return None


def _news_item(raw):
    """yfinance 신/구 뉴스 스키마를 공통 형태로 정규화."""
    if not isinstance(raw, dict):
        return None
    title = publisher = link = published = None
    content = raw.get("content")
    if isinstance(content, dict):
        # 신규 스키마 (yfinance >= 0.2.40): {'content': {...}}
        title = content.get("title")
        prov = content.get("provider")
        if isinstance(prov, dict):
            publisher = prov.get("displayName")
        for key in ("canonicalUrl", "clickThroughUrl"):
            u = content.get(key)
            if isinstance(u, dict) and u.get("url"):
                link = u["url"]
                break
        published = content.get("pubDate") or content.get("displayTime")
    else:
        # 구 스키마: {'title','publisher','link','providerPublishTime'}
        title = raw.get("title")
        publisher = raw.get("publisher")
        link = raw.get("link")
        ts = raw.get("providerPublishTime")
        if ts:
            try:
                published = datetime.datetime.utcfromtimestamp(int(ts)).strftime("%Y-%m-%d")
            except Exception:
                published = None
    if not title or not link:
        return None
    if published and len(published) >= 10 and published[4] == "-":
        published = published[:10]   # ISO datetime -> 날짜만
    return {"title": title, "publisher": publisher,
            "link": link, "published": published}


def fetch_news(t, limit=6):
    """종목 관련 최근 뉴스 헤드라인 (실패해도 무시)."""
    try:
        raw = t.news or []
    except Exception:
        return []
    out = []
    for item in raw:
        n = _news_item(item)
        if n:
            out.append(n)
        if len(out) >= limit:
            break
    return out


def fetch_ticker(stock):
    tkr = stock["ticker"]
    t = yf.Ticker(tkr)

    # --- 과거 주가 이력 (주봉) ---
    hist = t.history(period=PERIOD, interval=INTERVAL)
    series = []
    if hist is not None and not hist.empty and "Close" in hist:
        for idx, close in hist["Close"].items():
            c = _clean(close)
            if c is None:
                continue
            try:
                date_str = idx.strftime("%Y-%m-%d")
            except Exception:
                date_str = str(idx)[:10]
            series.append([date_str, round(c, 4)])

    if not series:
        raise RuntimeError("가격 이력 없음")

    current = series[-1][1]
    prev_close = series[-2][1] if len(series) >= 2 else None
    change_pct = None
    if prev_close:
        change_pct = round((current - prev_close) / prev_close * 100.0, 2)

    # --- 기업/시세 메타데이터 (실패해도 무시) ---
    currency = None
    sector = industry = website = None
    market_cap = week52_high = week52_low = None
    try:
        fi = t.fast_info
        currency = getattr(fi, "currency", None)
        week52_high = _clean(getattr(fi, "year_high", None))
        week52_low = _clean(getattr(fi, "year_low", None))
        market_cap = _clean(getattr(fi, "market_cap", None))
        lp = _clean(getattr(fi, "last_price", None))
        if lp is not None:
            current = round(lp, 4)
    except Exception:
        pass

    try:
        info = t.info or {}
        currency = info.get("currency") or currency
        sector = info.get("sector") or sector
        industry = info.get("industry") or industry
        website = info.get("website") or website
        market_cap = _clean(info.get("marketCap")) or market_cap
        week52_high = _clean(info.get("fiftyTwoWeekHigh")) or week52_high
        week52_low = _clean(info.get("fiftyTwoWeekLow")) or week52_low
        cp = _clean(info.get("regularMarketPrice"))
        if cp is not None:
            current = round(cp, 4)
        pc = _clean(info.get("regularMarketPreviousClose"))
        if pc is not None:
            prev_close = round(pc, 4)
            if prev_close:
                change_pct = round((current - prev_close) / prev_close * 100.0, 2)
    except Exception:
        pass

    # --- 최근 뉴스 (실패해도 무시) ---
    news = fetch_news(t)

    return {
        "name": stock["name"],
        "domain": stock["loc"],
        "ticker": tkr,
        "desc": stock["desc"],
        "down": stock["down"],
        "up": stock["up"],
        "currency": currency,
        "current": current,
        "prev_close": prev_close,
        "change_pct": change_pct,
        "week52_high": week52_high,
        "week52_low": week52_low,
        "sector": sector,
        "industry": industry,
        "market_cap": market_cap,
        "website": website,
        "news": news,
        "series": series,
    }


def sync_thresholds(stocks_path=STOCKS_PATH, history_path=OUT_PATH, fetch_missing=False, fetcher=None):
    """history.json 의 임계값/이름/도메인/설명을 stock.txt 와 일치시킨다.

    대시보드는 history.json(스냅샷)을 읽지만 임계값은 알림 발동 시 stock.txt 에서
    수시로 바뀐다(±10% 자동 조정). 시세를 다시 수집하지 않고(네트워크 호출 없음)
    이 필드들만 맞춰서 화면의 임계값이 stock.txt 와 어긋나지 않게 한다.
    시세·차트·generated_at 은 건드리지 않으며, 변경이 없으면 파일을 쓰지 않는다.

    - stock.txt 에서 삭제된 종목은 history.json 에서도 제거한다(에디터에서 지운 종목이
      다음 전체 수집 때까지 화면에 남는 문제 방지).
    - fetch_missing=True 이면 stock.txt 에 새로 추가된 종목만 시세를 수집해 추가한다
      (에디터에서 추가한 종목이 바로 화면에 나타나도록). 수집 실패는 무시하고 다음
      전체 수집에 맡긴다.

    반환: [(ticker, field, old, new), ...]
    """
    history_path = Path(history_path)
    if not history_path.exists():
        return []
    data = json.loads(history_path.read_text(encoding="utf-8"))
    tickers = data.get("tickers", {})
    stocks = load_stocks(Path(stocks_path))

    changes = []
    for s in stocks:
        t = tickers.get(s["ticker"])
        if t is None:      # 아직 시세가 수집되지 않은 신규 종목
            if not fetch_missing:
                continue   # 다음 전체 수집 때 추가됨
            try:
                tickers[s["ticker"]] = (fetcher or fetch_ticker)(s)
                changes.append((s["ticker"], "added", None, s["name"]))
            except Exception as e:
                print(f"[dashboard] 신규 종목 {s['ticker']} 수집 실패(다음 전체 수집 때 재시도): {e}",
                      file=sys.stderr)
            continue
        want = {"name": s["name"], "domain": s["loc"], "desc": s["desc"],
                "down": s["down"], "up": s["up"]}
        for field, new in want.items():
            if t.get(field) != new:
                changes.append((s["ticker"], field, t.get(field), new))
                t[field] = new

    wanted = {s["ticker"] for s in stocks}
    if wanted:             # stock.txt 가 비어 있으면(파손 등) 대시보드를 통째로 비우지 않는다
        for tkr in [k for k in tickers if k not in wanted]:
            changes.append((tkr, "removed", tickers[tkr].get("name"), None))
            del tickers[tkr]

    if changes:
        # stock.txt 순서대로 재정렬(추가/삭제가 있을 때만) 및 도메인/개수 갱신
        if any(field in ("added", "removed") for _, field, _, _ in changes):
            data["tickers"] = {s["ticker"]: tickers[s["ticker"]] for s in stocks if s["ticker"] in tickers}
            data["count"] = len(data["tickers"])
        if any(field in ("domain", "added", "removed") for _, field, _, _ in changes):
            domains = []
            for s in stocks:
                if s["loc"] and s["loc"] not in domains and s["ticker"] in tickers:
                    domains.append(s["loc"])
            data["domains"] = domains
        history_path.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    return changes


def main():
    if "--sync-thresholds" in sys.argv:
        changes = sync_thresholds(fetch_missing="--fetch-missing" in sys.argv)
        for tkr, field, old, new in changes:
            print(f"[dashboard] 동기화 {tkr} {field}: {old!r} -> {new!r}")
        print(f"[dashboard] 임계값 동기화 완료 (변경 {len(changes)}건)")
        return

    stocks = load_stocks(STOCKS_PATH)
    print(f"[dashboard] {len(stocks)}개 종목 데이터 수집 시작 "
          f"(period={PERIOD}, interval={INTERVAL})")

    tickers = {}
    errors = []
    domains = []
    for s in stocks:
        if s["loc"] and s["loc"] not in domains:
            domains.append(s["loc"])
        try:
            data = fetch_ticker(s)
            tickers[s["ticker"]] = data
            print(f"  ✓ {s['ticker']:<14} {s['name']} "
                  f"({len(data['series'])} pts)")
        except Exception as e:
            msg = f"{s['ticker']}: {e}"
            errors.append(msg)
            print(f"  ✗ {msg}", file=sys.stderr)

    now = datetime.datetime.now(pytz.timezone(TZ))
    out = {
        "generated_at": now.isoformat(),
        "period": PERIOD,
        "interval": INTERVAL,
        "domains": domains,
        "count": len(tickers),
        "tickers": tickers,
        "errors": errors,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"[dashboard] 저장 완료: {OUT_PATH} "
          f"(성공 {len(tickers)} / 실패 {len(errors)})")


if __name__ == "__main__":
    main()
