import type { Metadata } from "next";
import { Legacy } from "../../components/console/Legacy.tsx";

export const metadata: Metadata = { title: "내 지원사업 · 마루", robots: { index: false } };

export default function Page() {
  return <Legacy where="me" title="내 지원사업" rest="" what="내 지원사업 화면" />;
}
