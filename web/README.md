# 마루 프론트 (web/)

소개 홈(`/`), 대시보드(`/dashboard`), 콘솔(`/console/...`). Next.js 정적 내보내기라 서버 코드가 없고, Vercel에 그대로 올린다.

```bash
npm ci
npm test          # 주소 # 해석, 링크 거르기
npm run dev       # http://localhost:3000
npm run build     # out/
```

- `NEXT_PUBLIC_API_URL`: 백엔드 주소. 없으면 대시보드는 데모 자료(`public/demo/dashboard.json`)를 그리고, 홈은 콘솔 버튼을 숨긴다.
- 대시보드 주소: `/dashboard#app=<앱>&v=<판>&token=<내 링크 토큰>`. 토큰은 읽자마자 주소에서 지우고 이 탭의 sessionStorage에만 둔다. `/dashboard#demo`는 데모.
- 콘솔 주소: `/console#token=<내 링크 토큰>`. 토큰은 대시보드와 같이 이 탭에만 두고, 화면 사이를 오갈 때 주소에 싣지 않는다. 앱 하나는 `/console/app?app=<앱>`(정적 내보내기라 동적 경로 대신 쿼리). 백엔드 API는 `src/noticedelta/web/console_api.py`.
- 데모 자료는 저장소 뿌리에서 `uv run python scripts/export_dashboard_demo.py`로 다시 만든다.
- 배포 순서는 [docs/deploy.md](../docs/deploy.md)의 "프론트(Vercel) 떼어 두기".
