"""발표 B판(/talk/b)이 쓰는 떠 온 데이터를 만든다. 저장소 뿌리에서 돌린다.

- 바람마켓 검색: 운영 공개 검색 API를 지금 불러 상위 4개를 남긴다(가상 FAQ·약관).
- 약관 바뀜: demo-data/shop/terms-v1.json과 terms-v2.json을 조항마다 맞춘다.
"""

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://maru-api.pusan.dev/api/public/apps/shop-help/search?q="
QUESTIONS = ["반품 언제까지 돼요", "반품 배송비 누가 내요", "적립금 언제 사라져요"]
FIELD = re.compile(r"^([a-z_]+):\s([\s\S]*)$")


def body_of(text: str) -> str:
    keep = []
    for line in text.split("\n"):
        m = FIELD.match(line)
        if not m:
            keep.append(line)
        elif m.group(1) == "body":
            keep.append(m.group(2))
    return " ".join(s.strip() for s in keep if s.strip())


def search(q: str) -> list[dict]:
    req = urllib.request.Request(
        API + urllib.parse.quote(q), headers={"Origin": "https://maru.pusan.dev"}
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        hits = json.load(r)["hits"]
    return [
        {"title": h["title"], "source": h["source"], "body": body_of(h["text"])} for h in hits[:4]
    ]


def terms() -> dict:
    a = {
        r["id"]: r
        for r in json.loads(Path("demo-data/shop/terms-v1.json").read_text(encoding="utf-8"))
    }
    b = {
        r["id"]: r
        for r in json.loads(Path("demo-data/shop/terms-v2.json").read_text(encoding="utf-8"))
    }
    rows = []
    for k in sorted(set(a) | set(b)):
        old, new = a.get(k), b.get(k)
        kind = (
            "same"
            if old == new
            else ("added" if old is None else ("removed" if new is None else "changed"))
        )
        rows.append(
            {
                "id": k,
                "title": (new or old)["title"],
                "kind": kind,
                "before": old["body"] if old else None,
                "after": new["body"] if new else None,
            }
        )
    return {"v1": len(a), "v2": len(b), "rows": rows}


data = {"searches": [{"q": q, "hits": search(q)} for q in QUESTIONS], "terms": terms()}
out = "web/components/talk-b/data.ts"
with open(out, "w", encoding="utf-8", newline="\n") as f:
    f.write(
        "// 발표 B판의 떠 온 데이터. 2026-12-09에 운영 공개 검색과 demo-data 약관에서 만들었다(가상 자료).\n"
    )
    f.write("// 다시 만들려면 저장소 뿌리에서 python scripts/talk_b_data.py를 돌린다.\n")
    f.write(
        "export const DATA = " + json.dumps(data, ensure_ascii=False, indent=2) + " as const;\n"
    )
print("wrote", out)
