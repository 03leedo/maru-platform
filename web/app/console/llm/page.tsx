import type { Metadata } from "next";
import { ConsoleLlm } from "../../../components/console/Llm.tsx";

export const metadata: Metadata = { title: "에이전트 앱 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleLlm />;
}
