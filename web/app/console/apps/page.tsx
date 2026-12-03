import type { Metadata } from "next";
import { ConsoleApps } from "../../../components/console/Overview.tsx";

export const metadata: Metadata = { title: "내 앱 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleApps />;
}
