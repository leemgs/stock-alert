/* Stock Alert — stock.txt 파서 / 형식 검사 / 병합 (대시보드 에디터용, DOM 비의존)
 *
 * stock.txt 한 줄 형식:  도메인, 종목명, 티커, 하락(매수), 상승(매도), 설명
 *   - '#' 으로 시작하는 줄은 주석, 빈 줄은 무시
 *   - 설명(6번째 필드)에는 쉼표가 들어가도 된다(나머지를 모두 설명으로 합침)
 *
 * 검사 규칙은 src/multi_stock_alert.py 의 validate_stocks() 와 같게 유지한다.
 * 브라우저: window.StockTxt / Node(테스트): module.exports
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.StockTxt = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var NUM_RE = /^\d+(\.\d+)?$/;

  function splitLines(text) {
    var lines = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
    if (lines.length && lines[lines.length - 1] === "") lines.pop();   // 끝의 개행 1개는 줄로 세지 않음
    return lines;
  }
  function splitFields(line) {
    var parts = line.split(",").map(function (p) { return p.trim(); });
    var n = parts.length;
    while (parts.length < 6) parts.push("");
    return { n: n, f: parts.slice(0, 5).concat([parts.slice(5).join(", ").trim()]) };
  }
  function numOrNull(v) {
    if (v === "" || v == null) return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  }
  /** 숫자를 stock.txt 표기로 (불필요한 .0 제거, 소수 2자리까지) */
  function fmtNum(v) {
    if (v === "" || v == null) return "";
    var n = Number(v);
    if (!isFinite(n)) return String(v).trim();
    return String(Math.round(n * 100) / 100);
  }

  /** 텍스트를 줄 단위로 분석한다. 반환: [{no, raw, kind:"blank"|"comment"|"entry", n, entry}] */
  function parseLines(text) {
    return splitLines(text).map(function (raw, i) {
      var s = raw.trim();
      if (!s) return { no: i + 1, raw: raw, kind: "blank" };
      if (s.charAt(0) === "#") return { no: i + 1, raw: raw, kind: "comment" };
      var sp = splitFields(s), f = sp.f;
      return {
        no: i + 1, raw: raw, kind: "entry", n: sp.n,
        entry: { domain: f[0], name: f[1], ticker: f[2], downStr: f[3], upStr: f[4],
                 down: NUM_RE.test(f[3]) ? Number(f[3]) : null, up: NUM_RE.test(f[4]) ? Number(f[4]) : null, desc: f[5] }
      };
    });
  }

  /** 알림 봇이 실제로 감시하는 종목 목록 (형식이 틀린 줄은 제외) */
  function parseEntries(text) {
    return parseLines(text).filter(function (l) {
      return l.kind === "entry" && l.n >= 5 && l.entry.ticker && (l.entry.down != null || l.entry.up != null);
    }).map(function (l) {
      var e = l.entry;
      return { domain: e.domain, name: e.name, ticker: e.ticker, down: e.down, up: e.up, desc: e.desc };
    });
  }

  /** 형식 검사. 반환: {problems:[{line, level:"error"|"warn", msg}], errors, warnings, count} */
  function validate(text) {
    var problems = [], seen = Object.create(null), count = 0;
    function add(line, level, msg) { problems.push({ line: line, level: level, msg: msg }); }
    parseLines(text).forEach(function (l) {
      if (l.kind !== "entry") return;
      if (l.n < 5) { add(l.no, "error", "필드가 " + l.n + "개뿐입니다 (도메인, 종목명, 티커, 하락, 상승, 설명)"); return; }
      var e = l.entry;
      count++;
      if (!e.ticker) add(l.no, "error", "티커가 비어 있습니다");
      if (!e.name) add(l.no, "error", "종목명이 비어 있습니다");
      if (!e.domain) add(l.no, "warn", "도메인이 비어 있습니다");
      var vals = {};
      [["하락(매수)", e.downStr, "down"], ["상승(매도)", e.upStr, "up"]].forEach(function (x) {
        var label = x[0], v = x[1];
        vals[x[2]] = null;
        if (!v) return;
        if (!NUM_RE.test(v)) { add(l.no, "error", label + " 값 '" + v + "' 이(가) 숫자가 아닙니다 (천단위 쉼표·통화기호 금지)"); return; }
        vals[x[2]] = Number(v);
        if (vals[x[2]] <= 0) add(l.no, "error", label + " 값은 0보다 커야 합니다");
      });
      if (!e.downStr && !e.upStr) add(l.no, "warn", "하락/상승 값이 모두 비어 있어 감시 대상에서 제외됩니다");
      if (vals.down != null && vals.up != null && vals.down >= vals.up)
        add(l.no, "error", "하락(매수) " + e.downStr + " 이(가) 상승(매도) " + e.upStr + " 보다 작아야 합니다");
      if (l.n > 6) add(l.no, "warn", "쉼표가 6개 필드보다 많습니다 — 설명의 쉼표는 괜찮지만 숫자의 천단위 쉼표인지 확인하세요");
      if (e.ticker) {
        if (seen[e.ticker]) add(l.no, "error", "티커 " + e.ticker + " 중복 (" + seen[e.ticker] + "번째 줄)");
        else seen[e.ticker] = l.no;
      }
    });
    var errors = problems.filter(function (p) { return p.level === "error"; }).length;
    return { problems: problems, errors: errors, warnings: problems.length - errors, count: count };
  }

  function norm(e) {
    return { domain: String(e.domain || "").trim(), name: String(e.name || "").trim(), ticker: String(e.ticker || "").trim(),
             down: numOrNull(e.down), up: numOrNull(e.up), desc: String(e.desc || "").replace(/[\r\n]+/g, " ").trim() };
  }
  function entryLine(e) {
    return [e.domain, e.name, e.ticker, fmtNum(e.down), fmtNum(e.up), e.desc].join(", ").replace(/\s+$/, "");
  }

  /** 표 편집 내용을 GitHub 의 최신 stock.txt 에 3-way 병합한다.
   *
   *  base  : 편집을 시작한 기준 목록(대시보드 스냅샷)
   *  local : 표에서 편집한 목록
   *  remote: GitHub 의 최신 stock.txt 텍스트
   *
   *  사용자가 실제로 바꾼 필드(local ≠ base)만 remote 에 적용하므로, 주석·줄 순서와
   *  알림 봇이 그 사이 자동 조정한 다른 임계값, 대시보드에 아직 없는 종목이 보존된다.
   *  반환: {text, changed:[티커], added:[티커], removed:[티커]}
   */
  function mergeEdits(remoteText, base, local) {
    var bm = Object.create(null), lm = Object.create(null);
    (base || []).map(norm).forEach(function (e) { bm[e.ticker] = e; });
    var loc = (local || []).map(norm);
    loc.forEach(function (e) { lm[e.ticker] = e; });

    var FIELDS = ["domain", "name", "down", "up", "desc"];
    var edits = Object.create(null), adds = [], addMap = Object.create(null), removes = Object.create(null);
    loc.forEach(function (l) {
      var b = bm[l.ticker];
      if (!b) { adds.push(l); addMap[l.ticker] = l; return; }
      var ch = FIELDS.filter(function (f) { return l[f] !== b[f]; });
      if (ch.length) edits[l.ticker] = { e: l, fields: ch };
    });
    Object.keys(bm).forEach(function (t) { if (!lm[t]) removes[t] = true; });

    var out = [], changed = [], removed = [], moved = [], seenRemote = Object.create(null);
    parseLines(remoteText).forEach(function (l) {
      if (l.kind !== "entry" || !l.entry.ticker) { out.push(l.raw); return; }
      var t = l.entry.ticker;
      seenRemote[t] = true;
      if (removes[t]) { removed.push(t); return; }
      if (addMap[t]) {
        // 기준 목록에는 없지만 원격에는 이미 있는 종목(직전에 추가·커밋한 경우 등): 표의 값으로 맞춘다
        var want = addMap[t], have = norm(l.entry);
        var same = ["domain", "name", "down", "up", "desc"].every(function (f) { return want[f] === have[f]; });
        if (same) { out.push(l.raw); return; }
        changed.push(t);
        if (want.domain !== have.domain) moved.push({ domain: want.domain, line: entryLine(want) });
        else out.push(entryLine(want));
        return;
      }
      var ed = edits[t];
      if (!ed) { out.push(l.raw); return; }
      var parts = l.raw.split(",").map(function (p) { return p.trim(); });
      while (parts.length < 6) parts.push("");
      var cur = { domain: parts[0], name: parts[1], ticker: t, down: parts[3], up: parts[4], desc: parts.slice(5).join(", ").trim() };
      ed.fields.forEach(function (f) { cur[f] = (f === "down" || f === "up") ? fmtNum(ed.e[f]) : ed.e[f]; });
      var line = [cur.domain, cur.name, cur.ticker, cur.down, cur.up, cur.desc].join(", ").replace(/\s+$/, "");
      changed.push(t);
      if (ed.fields.indexOf("domain") >= 0) moved.push({ domain: cur.domain, line: line });   // 새 도메인 구역으로 이동
      else out.push(line);
    });
    // 사용자가 고쳤지만 원격에서 사라진 종목은 다시 추가한다
    Object.keys(edits).forEach(function (t) { if (!seenRemote[t]) adds.push(edits[t].e); });

    var added = [];
    adds.forEach(function (e) {
      if (seenRemote[e.ticker]) return;   // 이미 원격에 있는 티커는 위에서 처리됨(중복 추가 금지)
      moved.push({ domain: e.domain, line: entryLine(e) }); added.push(e.ticker);
    });
    moved.forEach(function (m) {
      var at = -1;
      for (var i = 0; i < out.length; i++) {
        var s = out[i].trim();
        if (!s || s.charAt(0) === "#") continue;
        if (s.split(",")[0].trim() === m.domain) at = i;
      }
      if (at >= 0) out.splice(at + 1, 0, m.line);
      else {
        while (out.length && out[out.length - 1].trim() === "") out.pop();
        if (out.length) out.push("");
        out.push("# === " + m.domain + " ===", m.line);
      }
    });
    return { text: out.join("\n") + "\n", changed: changed, added: added, removed: removed };
  }

  /** 줄 단위 변경 요약 (커밋 전 확인용). 반환: {added, removed} */
  function diffStat(oldText, newText) {
    var count = Object.create(null), added = 0, removed = 0;
    splitLines(oldText).forEach(function (l) { count[l] = (count[l] || 0) + 1; });
    splitLines(newText).forEach(function (l) { if (count[l] > 0) count[l]--; else added++; });
    Object.keys(count).forEach(function (k) { removed += count[k]; });
    return { added: added, removed: removed };
  }

  return { parseLines: parseLines, parseEntries: parseEntries, validate: validate, mergeEdits: mergeEdits,
           diffStat: diffStat, fmtNum: fmtNum, splitLines: splitLines };
});
