import type { Metadata } from "next";
import { MyPrograms } from "../../components/grants/Mine.tsx";

export const metadata: Metadata = { title: "내 지원사업 · 마루", robots: { index: false } };

export default function Page() {
  return <MyPrograms />;
}
