import type { Metadata } from "next";
import { ConsoleSources } from "../../../components/console/Sources.tsx";

export const metadata: Metadata = { title: "출처 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleSources />;
}
