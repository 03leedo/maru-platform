// 바람마켓(가상) 고객센터 검색: 마루 공개 검색 API를 토큰 없이 부른다.
// 결과 글은 textContent로만 넣는다(출처 글을 HTML로 해석하지 않는다).
(function () {
  "use strict";
  var body = document.body;
  var api = body.dataset.api;
  var app = body.dataset.app;
  var params = new URLSearchParams(location.search);
  // 개발할 때만: localhost에서 연 페이지는 ?api=로 로컬 서버를 가리킬 수 있다
  if (/^(localhost|127\.0\.0\.1)$/.test(location.hostname) && params.get("api")) {
    api = params.get("api");
  }
  var SOURCES = { shop_help: "자주 묻는 질문", shop_terms: "이용약관" };
  var form = document.getElementById("ask");
  var input = document.getElementById("q");
  var status = document.getElementById("status");
  var list = document.getElementById("results");

  function say(text, warn) {
    status.textContent = text;
    status.className = warn ? "status warn" : "status";
  }

  function el(tag, text, cls) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }

  // 결과는 글마다 하나이고, 글은 올린 파일의 칸을 줄마다 "칸: 값"으로 담는다. 본문 칸만 보인다.
  // 같은 글이 두 번 오면(예전 서버) 한 번만 보인다.
  var SKIP = /^…?(title|category|id):\s/;
  function articles(hits) {
    var order = [], byKey = {};
    hits.forEach(function (h) {
      var key = (h.source || "") + "|" + (h.title || "");
      if (!byKey[key]) {
        byKey[key] = { title: h.title || "", source: h.source, texts: [] };
        order.push(byKey[key]);
      }
      (h.text || "").split("\n").forEach(function (line) {
        var text = line.trim();
        if (h.title && text.indexOf(h.title) === 0) text = text.slice(h.title.length).trim();
        if (!text || SKIP.test(text)) return;
        text = text.replace(/^…?body:\s/, "");
        if (byKey[key].texts.indexOf(text) < 0) byKey[key].texts.push(text);
      });
    });
    return order;
  }

  function show(found) {
    list.replaceChildren();
    found.forEach(function (a) {
      var li = el("li");
      li.appendChild(el("h2", a.title));
      if (a.texts.length) li.appendChild(el("p", a.texts.join(" ")));
      var from = el("p", "", "from");
      from.appendChild(el("b", "근거 "));
      from.appendChild(document.createTextNode(SOURCES[a.source] || "고객센터 자료"));
      li.appendChild(from);
      list.appendChild(li);
    });
  }

  function ask(q) {
    q = q.trim();
    if (!q) return;
    input.value = q;
    say("찾는 중이에요…");
    var url = api + "/api/public/apps/" + encodeURIComponent(app) + "/search?q=" + encodeURIComponent(q);
    fetch(url, { headers: { Accept: "application/json" } })
      .then(function (r) {
        if (r.status === 429) throw new Error("잠시 뒤에 다시 찾아 주세요. 너무 자주 찾았어요.");
        if (!r.ok) throw new Error("지금은 검색이 안 돼요. 1:1 문의를 남겨 주세요.");
        return r.json();
      })
      .then(function (data) {
        var found = articles(data.hits || []);
        show(found);
        if (!found.length) say("찾는 답이 없어요. 다른 말로 찾거나 1:1 문의를 남겨 주세요.");
        else say("'" + q + "'에 맞는 답 " + found.length + "개" + (data.vectors ? " (뜻이 비슷한 글까지)" : ""));
      })
      .catch(function (e) {
        list.replaceChildren();
        say(e.message || "지금은 검색이 안 돼요.", true);
      });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    ask(input.value);
  });
  document.querySelectorAll(".chips button").forEach(function (b) {
    b.addEventListener("click", function () { ask(b.dataset.q); });
  });
  if (params.get("q")) ask(params.get("q"));
})();
