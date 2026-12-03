import { test } from "node:test";
import assert from "node:assert/strict";
import { calendarUrl, dDay, formAttributes, groupOf, meLink } from "./grants.ts";

test("form values go to the backend as JSON attributes; empty fields are left out", () => {
  const f = new FormData();
  f.set("founded_on", "2021-01-01");
  f.set("ceo_birth_date", "");
  f.set("region_sido", "부산");
  f.set("revenue_krw", "300,000,000");
  f.set("employees", "3");
  f.set("is_restart", "on");
  assert.deepEqual(formAttributes(f), {
    founded_on: "2021-01-01", region_sido: "부산", revenue_krw: "300,000,000", employees: "3",
    is_pre_founder: false, is_women_owned: false, is_restart: true,
  });
});

test("deadline labels count days from the as-of date", () => {
  assert.equal(dDay(3), "D-3");
  assert.equal(dDay(0), "오늘 마감");
  assert.equal(dDay(-1), "마감 지남");
  assert.equal(dDay(null), "마감일 확인 필요");
});

test("the calendar link keeps the token in the path, because calendar apps cannot send headers", () => {
  assert.equal(calendarUrl("https://api.maru.example/", "t/1"), "https://api.maru.example/p/t%2F1/calendar.ics");
});

test("unknown groups fall back to eligible", () => {
  assert.equal(groupOf("near"), "near");
  assert.equal(groupOf("bogus"), "eligible");
  assert.equal(groupOf(null), "eligible");
});

test("my bookmark link keeps the token after #, so it never reaches a server log", () => {
  assert.equal(meLink("https://maru.example/", "t/1"), "https://maru.example/me#token=t%2F1");
});
