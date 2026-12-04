// 대시보드 에디터 로직(docs/assets/stocktxt.js) 테스트 — 실행: node --test test/
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const S = require("../docs/assets/stocktxt.js");

const REAL = fs.readFileSync(path.join(__dirname, "..", "data", "stock.txt"), "utf8");

test("실제 stock.txt 는 오류 없이 통과한다", () => {
  const v = S.validate(REAL);
  assert.equal(v.errors, 0, JSON.stringify(v.problems));
  assert.ok(v.count > 10);
  assert.equal(S.parseEntries(REAL).length, v.count);
});

test("흔한 실수를 줄 번호와 함께 잡는다 (Python validate_stocks 와 같은 규칙)", () => {
  const v = S.validate([
    "# ok",
    "AI, Good, G, 10, 20, fine",
    "AI, BadNum, B, 1O0, 200, letter O",
    "AI, Inverted, I, 300, 200, down>=up",
    "AI, Dup, G, 10, 20, dup",
    "AI, Short, S",
    "AI, NoThr, N, , , none",
    "AI, Comma, C, 1,200, 3,000, thousands",
  ].join("\n") + "\n");
  const by = {};
  v.problems.forEach(p => (by[p.line] = by[p.line] || new Set()).add(p.level));
  assert.equal(by[2], undefined);
  assert.deepEqual([...by[3]], ["error"]);
  assert.deepEqual([...by[4]], ["error"]);
  assert.deepEqual([...by[5]], ["error"]);
  assert.deepEqual([...by[6]], ["error"]);
  assert.deepEqual([...by[7]], ["warn"]);
  assert.ok(by[8].has("warn"));
});

test("설명의 쉼표를 보존한다", () => {
  assert.equal(S.parseEntries("AI, N, T, 1, 2, a, b, c\n")[0].desc, "a, b, c");
});

const REMOTE = [
  "# === AI ===",
  "AI, Alpha, AAA, 90.00, 200, 봇이 방금 100→90 으로 조정함",
  "AI, Beta, BBB, 10, 20, b",
  "",
  "# === IT ===",
  "IT, Gamma, GGG, 5, 9, 대시보드에 아직 없는 종목",
  "IT, Delta, DDD, 1, 2, d",
  "",
].join("\n");
const BASE = [   // 대시보드 스냅샷(조금 오래됨: AAA 의 하락값이 아직 100, GGG 없음)
  { domain: "AI", name: "Alpha", ticker: "AAA", down: 100, up: 200, desc: "봇이 방금 100→90 으로 조정함" },
  { domain: "AI", name: "Beta", ticker: "BBB", down: 10, up: 20, desc: "b" },
  { domain: "IT", name: "Delta", ticker: "DDD", down: 1, up: 2, desc: "d" },
];
const clone = () => JSON.parse(JSON.stringify(BASE));

test("병합: 편집이 없으면 원격 텍스트 그대로", () => {
  assert.equal(S.mergeEdits(REMOTE, BASE, clone()).text, REMOTE);
});

test("병합: 바꾼 필드만 적용하고 봇의 조정·주석·미지의 종목은 보존", () => {
  const local = clone();
  local[1].up = "25";                 // 폼 입력값은 문자열
  const r = S.mergeEdits(REMOTE, BASE, local);
  assert.deepEqual(r.changed, ["BBB"]);
  assert.equal(r.text, REMOTE.replace("AI, Beta, BBB, 10, 20, b", "AI, Beta, BBB, 10, 25, b"));
  assert.ok(r.text.includes("AAA, 90.00, 200"));   // 오래된 스냅샷 값(100)으로 되돌리지 않음
  assert.ok(r.text.includes("GGG"));
});

test("병합: 삭제 / 같은 도메인에 추가 / 새 도메인 추가 / 도메인 이동", () => {
  const local = clone().filter(e => e.ticker !== "DDD");
  local.push({ domain: "AI", name: "New", ticker: "NNN", down: "3", up: "", desc: "n" });
  local.push({ domain: "로봇", name: "Robo", ticker: "RRR", down: "", up: "7.5", desc: "" });
  local[1].domain = "IT";             // BBB 를 IT 로 이동
  const r = S.mergeEdits(REMOTE, BASE, local);
  assert.deepEqual(r.removed, ["DDD"]);
  assert.deepEqual(r.added.sort(), ["NNN", "RRR"]);
  assert.equal(r.text, [
    "# === AI ===",
    "AI, Alpha, AAA, 90.00, 200, 봇이 방금 100→90 으로 조정함",
    "AI, New, NNN, 3, , n",
    "",
    "# === IT ===",
    "IT, Gamma, GGG, 5, 9, 대시보드에 아직 없는 종목",
    "IT, Beta, BBB, 10, 20, b",
    "",
    "# === 로봇 ===",
    "로봇, Robo, RRR, , 7.5,",
    "",
  ].join("\n"));
  assert.equal(S.validate(r.text).errors, 0);
});

test("병합: 직전에 추가·커밋한 종목(스냅샷에는 아직 없음)을 다시 고쳐도 중복되지 않는다", () => {
  const local = clone();
  local.push({ domain: "IT", name: "Gamma", ticker: "GGG", down: "5", up: "9", desc: "대시보드에 아직 없는 종목" });
  assert.equal(S.mergeEdits(REMOTE, BASE, local).text, REMOTE);          // 값이 같으면 그대로
  local[3].up = "11";
  const r = S.mergeEdits(REMOTE, BASE, local);
  assert.deepEqual(r.changed, ["GGG"]);
  assert.deepEqual(r.added, []);
  assert.equal(r.text, REMOTE.replace("GGG, 5, 9,", "GGG, 5, 11,"));
});

test("병합 결과는 실제 파일에서도 한 줄만 바꾼다", () => {
  const base = S.parseEntries(REAL);
  const local = JSON.parse(JSON.stringify(base));
  local[3].down = 1234.5;
  const r = S.mergeEdits(REAL, base, local);
  assert.deepEqual(S.diffStat(REAL, r.text), { added: 1, removed: 1 });
});

test("diffStat / fmtNum", () => {
  assert.deepEqual(S.diffStat("a\nb\nc\n", "a\nB\nc\nd\n"), { added: 2, removed: 1 });
  assert.equal(S.fmtNum(100), "100");
  assert.equal(S.fmtNum("90.00"), "90");
  assert.equal(S.fmtNum(1476.234), "1476.23");
  assert.equal(S.fmtNum(""), "");
});
