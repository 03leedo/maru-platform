import { test } from "node:test";
import assert from "node:assert/strict";
import { barHeights, consoleHref, initial, inviteCode, inviteLink, kst, myAppLink, pct, runnerSetup, runnerState, safeDecode, takeHashToken } from "./console.ts";

test("item links go to the front's console screens", () => {
  assert.equal(consoleHref("approvals"), "/console/approvals");
  assert.equal(consoleHref("sources"), "/console/sources");
  assert.equal(consoleHref("apps/my-watch#status"), "/console/app?app=my-watch#status");
  assert.equal(consoleHref("apps/a b"), "/console/app?app=a%20b");
  assert.equal(consoleHref(""), null);
  assert.equal(consoleHref("https://evil.example"), null);
  assert.equal(consoleHref("../p/x"), null);
  assert.equal(consoleHref("apps/%E0"), "/console/app?app=%25E0"); // 깨진 % 부호도 던지지 않는다
});

test("safeDecode keeps text it cannot decode", () => {
  assert.equal(safeDecode("versions"), "versions");
  assert.equal(safeDecode("%ED%8C%90"), "판");
  assert.equal(safeDecode("%E0"), "%E0");
});

test("the badge letter skips the (가상) mark", () => {
  assert.equal(initial("(가상) 학원 공지 지킴이"), "학");
  assert.equal(initial("지원사업 알림"), "지");
  assert.equal(initial(""), "");
});

test("times read in Korean time like the old console", () => {
  assert.equal(kst("2026-12-01T09:00:00+00:00"), "12월 1일 18:00");
  assert.equal(kst("2026-12-01T00:05:00Z"), "12월 1일 09:05");
  assert.equal(kst(null), "");
  assert.equal(kst("nope"), "");
});

test("bars are relative to the tallest day and ratios become widths", () => {
  assert.deepEqual(barHeights([0, 2, 4]), [0, 50, 100]);
  assert.deepEqual(barHeights([0, 0]), [0, 0]);
  assert.equal(pct(0.1234), "12.3%");
  assert.equal(pct(2), "100%");
});

test("a token in the hash is taken out, other hash parts stay", () => {
  assert.deepEqual(takeHashToken("#token=abc"), { token: "abc", hash: "" });
  assert.deepEqual(takeHashToken("#versions"), { token: null, hash: "#versions" });
  assert.deepEqual(takeHashToken(""), { token: null, hash: "" });
});

test("invite links keep the code after # so the front server never sees it", () => {
  assert.equal(inviteLink("https://maru.example/", "a/b c"), "https://maru.example/invite#code=a%2Fb+c");
  assert.equal(inviteCode("#code=a%2Fb+c"), "a/b c");
  assert.equal(inviteCode("#code="), null);
  assert.equal(inviteCode(""), null);
});

test("my app link carries the token after # only", () => {
  assert.equal(myAppLink("https://maru.example/", "watch-board", "t/1"),
    "https://maru.example/me/a?app=watch-board#token=t%2F1");
  // 첫 지켜보기 뒤에 옮길 주소: 탭 저장소가 막혀도 토큰이 주소에 실려 간다
  assert.equal(myAppLink("", "watch-board", "t", { elsewhere: "2" }),
    "/me/a?app=watch-board&elsewhere=2#token=t");
});

test("runner state says whether it is reporting", () => {
  const now = new Date("2026-12-04T09:10:00Z");
  const base = { revoked_at: null, last_seen_at: null };
  assert.deepEqual(runnerState({ ...base }, now), { tone: "wait", text: "아직 보고가 없습니다" });
  assert.deepEqual(runnerState({ ...base, last_seen_at: "2026-12-04T09:05:00Z" }, now), { tone: "ok", text: "5분 전에 보고" });
  assert.deepEqual(runnerState({ ...base, last_seen_at: "2026-12-04T09:10:00Z" }, now), { tone: "ok", text: "방금 보고" });
  assert.deepEqual(runnerState({ ...base, last_seen_at: "2026-12-04T07:00:00Z" }, now), { tone: "stale", text: "2시간 넘게 보고가 없습니다" });
  assert.deepEqual(runnerState({ ...base, last_seen_at: "2026-12-04T08:50:00Z" }, now), { tone: "stale", text: "20분 넘게 보고가 없습니다" });
  assert.deepEqual(runnerState({ revoked_at: "2026-12-04T08:00:00Z", last_seen_at: "2026-12-04T09:05:00Z" }, now), { tone: "off", text: "끊음" });
});

test("runner setup lines carry the api address and the token", () => {
  assert.equal(runnerSetup("https://api.example/", "t0k"),
    "NOTICEDELTA_RUNNER_URL=https://api.example\nNOTICEDELTA_RUNNER_TOKEN=t0k");
});
