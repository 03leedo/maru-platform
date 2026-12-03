import type { Metadata } from "next";
import { DashboardApp } from "../../components/DashboardApp.tsx";

export const metadata: Metadata = { title: "대시보드 · 마루", robots: { index: false } };

export default function Page() {
  return <DashboardApp />;
}
