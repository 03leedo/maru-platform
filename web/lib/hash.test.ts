import { test } from "node:test";
import assert from "node:assert/strict";
import { parseHash, plan } from "./hash.ts";

test("reads app, version and token from the hash", () => {
  assert.deepEqual(parseHash("#app=watch-board&v=2&token=abc%2F1"), {
    app: "watch-board", version: 2, token: "abc/1", demo: false,
  });
});

test("ignores bad versions and empty values", () => {
  assert.deepEqual(parseHash("#app=&v=x"), { app: null, version: null, token: null, demo: false });
  assert.deepEqual(parseHash(""), { app: null, version: null, token: null, demo: false });
});

test("#demo asks for the demo", () => {
  assert.equal(parseHash("#demo").demo, true);
});

test("plan: demo when asked, when there is no API, or no app", () => {
  const api = "https://api.example";
  assert.equal(plan({ app: "a", version: null, token: "t", demo: true }, api, null).kind, "demo");
  assert.equal(plan({ app: "a", version: null, token: "t", demo: false }, "", null).kind, "demo");
  assert.equal(plan({ app: null, version: null, token: null, demo: false }, api, null).kind, "demo");
});

test("plan: asks for the token when it is missing, uses the stored one otherwise", () => {
  const api = "https://api.example/";
  const h = { app: "a b", version: 3, token: null, demo: false };
  assert.equal(plan(h, api, null).kind, "token");
  const p = plan(h, api, "saved");
  assert.equal(p.kind, "fetch");
  if (p.kind === "fetch") {
    assert.equal(p.url, "https://api.example/api/apps/a%20b/dashboard?version=3");
    assert.equal(p.token, "saved");
  }
});

test("plan: the token in the hash wins over the stored one", () => {
  const p = plan({ app: "a", version: null, token: "new", demo: false }, "https://x", "old");
  assert.ok(p.kind === "fetch" && p.token === "new" && p.url === "https://x/api/apps/a/dashboard");
});

test("safeUrl keeps only http(s) links", async () => {
  const { safeUrl } = await import("./hash.ts");
  assert.equal(safeUrl("https://a.example/x"), "https://a.example/x");
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl(" JAVASCRIPT:alert(1)"), null);
  assert.equal(safeUrl(null), null);
});

test("tokenFrom takes the token out of whatever is pasted", async () => {
  const { tokenFrom } = await import("./hash.ts");
  assert.equal(tokenFrom("https://maru.example/p/abc123/console"), "abc123");
  assert.equal(tokenFrom("https://front.example/dashboard#app=a&v=2&token=tok%2F9"), "tok/9");
  assert.equal(tokenFrom("  rawtoken  "), "rawtoken");
  assert.equal(tokenFrom("https://front.example/dashboard#app=a"), null);
  assert.equal(tokenFrom(""), null);
});

test("hashWithoutToken keeps app and version without URLSearchParams.size", async () => {
  const { hashWithoutToken } = await import("./hash.ts");
  assert.equal(hashWithoutToken({ app: "a b", version: 2, token: "t", demo: false }), "#app=a+b&v=2");
  assert.equal(hashWithoutToken({ app: null, version: null, token: "t", demo: false }), "");
});
