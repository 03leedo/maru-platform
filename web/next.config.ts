import type { NextConfig } from "next";

// 정적 내보내기: Vercel(또는 어떤 정적 호스팅)에 out/을 올린다. 서버 코드는 없다.
const config: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  poweredByHeader: false,
};

export default config;
