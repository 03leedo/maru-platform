// 파서 서비스 (k3s 배포, docs/deploy-k3s.md). 쿠버네티스에서는 워커가 docker 소켓을 가질 수 없어서
// 파서를 따로 띄운다. 요청마다 parse.mjs를 새 프로세스로 돌려 파일끼리 상태가 섞이지 않게 한다.
// 파드에는 밖으로 나가는 연결이 없다(NetworkPolicy). 응답 본문은 parse.mjs의 표준 출력 그대로다.
//
//   POST /parse   본문: 파일 바이트, 머리글 X-Mime: 파일 형식  →  200 + "@@PARSED@@{...}" 줄
//   GET  /healthz                                              →  200 ok
import { spawn } from "node:child_process";
import { createServer } from "node:http";

const PORT = Number(process.env.PORT || 8080);
const MAX_BYTES = Number(process.env.MAX_BYTES || 50 * 1024 * 1024);
const MAX_OUTPUT = 64 * 1024 * 1024;
const TIMEOUT_MS = Number(process.env.TIMEOUT_MS || 170_000);
const MAX_RUNNING = Number(process.env.MAX_RUNNING || 2); // 동시에 도는 파싱 프로세스
const MAX_WAITING = Number(process.env.MAX_WAITING || 20); // 넘으면 503(워커가 나중에 다시)
const MIMES = new Set(["application/x-hwp", "application/hwp+zip", "application/pdf"]);

let running = 0;
const waiting = [];

function acquire() {
  if (running < MAX_RUNNING) {
    running++;
    return Promise.resolve(true);
  }
  if (waiting.length >= MAX_WAITING) return Promise.resolve(false);
  return new Promise((resolve) => waiting.push(resolve));
}

function release() {
  const next = waiting.shift();
  if (next) next(true);
  else running--;
}

function parse(body, mime) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, ["/parser/parse.mjs", mime], { stdio: ["pipe", "pipe", "ignore"] });
    const out = [];
    let size = 0;
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGKILL");
    }, TIMEOUT_MS);
    child.stdout.on("data", (c) => {
      size += c.length;
      if (size <= MAX_OUTPUT) out.push(c);
    });
    child.on("close", () => {
      clearTimeout(timer);
      resolve(timedOut ? null : Buffer.concat(out));
    });
    child.stdin.on("error", () => {});
    child.stdin.end(body);
  });
}

function reply(res, code, body) {
  res.writeHead(code, { "Content-Type": "text/plain; charset=utf-8" });
  res.end(body);
}

createServer((req, res) => {
  if (req.method === "GET" && req.url === "/healthz") return reply(res, 200, "ok");
  if (req.method !== "POST" || req.url !== "/parse") return reply(res, 404, "not found");
  const mime = String(req.headers["x-mime"] || "");
  if (!MIMES.has(mime)) return reply(res, 415, "unsupported mime");
  const chunks = [];
  let size = 0;
  let tooLarge = false;
  req.on("data", (c) => {
    size += c.length;
    if (size > MAX_BYTES) tooLarge = true;
    else chunks.push(c);
  });
  req.on("end", async () => {
    if (tooLarge) return reply(res, 413, "too large");
    if (!(await acquire())) return reply(res, 503, "busy");
    try {
      const out = await parse(Buffer.concat(chunks), mime);
      if (out === null) reply(res, 504, "timeout");
      else reply(res, 200, out);
    } finally {
      release();
    }
  });
}).listen(PORT, () => console.log(`parser service :${PORT}`));
