import { test } from "node:test";
import assert from "node:assert/strict";
import { store, stored } from "./session.ts";

// node에는 sessionStorage가 없다: 저장소가 막힌 창(사생활 보호 등)과 같다.
test("when tab storage is blocked the token still lives in memory for this page, and store says it did not persist", () => {
  assert.equal(store("t-1"), false);
  assert.equal(stored(), "t-1");
  store(null);
  assert.equal(stored(), null);
});
