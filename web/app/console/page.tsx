import type { Metadata } from "next";
import { ConsoleHome } from "../../components/console/Overview.tsx";

export const metadata: Metadata = { title: "주의할 일 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleHome />;
}
