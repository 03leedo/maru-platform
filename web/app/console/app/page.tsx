import type { Metadata } from "next";
import { ConsoleApp } from "../../../components/console/AppDetail.tsx";

export const metadata: Metadata = { title: "앱 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleApp />;
}
