import type { Metadata } from "next";
import { DeleteMe } from "../../../components/grants/Mine.tsx";

export const metadata: Metadata = { title: "내 정보 지우기 · 마루", robots: { index: false } };

export default function Page() {
  return <DeleteMe />;
}
