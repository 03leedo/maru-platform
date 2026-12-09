import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./maru.css";

export const metadata: Metadata = {
  title: "마루: RAG와 에이전트에 드는 일을 맡는 플랫폼",
  description: "마루는 자료 넣기, 근거 있는 검색, 바뀐 곳만 다시 읽기, 개인정보 보호를 맡고 앱과 웹사이트는 설정 한 장으로 가져다 씁니다.",
  referrer: "no-referrer",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <head>
        {/* eslint-disable-next-line @next/next/no-page-custom-font */}
        <link rel="stylesheet"
          href="https://cdn.jsdelivr.net/gh/sun-typeface/SUIT@55118d981336d8fce005eb62888c12c0568ef7b0/fonts/static/woff2/SUIT.css" />
      </head>
      <body>{children}</body>
    </html>
  );
}
