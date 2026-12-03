import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./maru.css";

export const metadata: Metadata = {
  title: "마루: 공공 출처 위에 앱을 설정 한 장으로",
  description: "마루는 출처 수집, 원문 맞추기, 판정, 알림, 개인정보 보호를 맡고 앱은 설정 한 장만 적는 플랫폼입니다.",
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
