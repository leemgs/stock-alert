const test = require("node:test");
const assert = require("node:assert/strict");
const S = require("../docs/assets/stocktxt.js");

test("validates prototype-named ticker keys without inherited entries", () => {
  const text = "test, Example, constructor, 1, 2, synthetic\n";
  assert.equal(S.validate(text).errors, 0);
  assert.equal(S.validate(text + text).errors, 1);
});

test("mergeEdits treats prototype-named ticker keys as ordinary entries", () => {
  const e = {domain: "test", name: "Example", ticker: "__proto__", down: 1, up: 2, desc: "synthetic"};
  const add = S.mergeEdits("", [], [e]);
  assert.deepEqual(add.added, ["__proto__"]);
  assert.deepEqual(S.parseEntries(add.text), [e]);
  const updated = S.mergeEdits(add.text, [e], [{...e, desc: "updated"}]);
  assert.deepEqual(updated.changed, ["__proto__"]);
  assert.equal(S.parseEntries(updated.text)[0].desc, "updated");
  assert.deepEqual(S.mergeEdits(updated.text, [{...e, desc: "updated"}], []).removed, ["__proto__"]);
});

test("diffStat counts prototype-named lines normally", () => {
  assert.deepEqual(S.diffStat("__proto__\nconstructor\n", "other\n"), {added: 1, removed: 2});
});
