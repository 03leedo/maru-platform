import type { Metadata } from "next";
import { Legacy } from "../../../components/console/Legacy.tsx";

export const metadata: Metadata = { title: "내 정보 지우기 · 마루", robots: { index: false } };

export default function Page() {
  return <Legacy where="me" title="내 정보 지우기" rest="/delete" what="내 정보 지우기" />;
}
