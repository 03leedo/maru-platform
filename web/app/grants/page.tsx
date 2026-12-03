import type { Metadata } from "next";
import { GrantsStart } from "../../components/grants/Profile.tsx";

export const metadata: Metadata = { title: "내 지원사업 찾기 · 마루" };

export default function Page() {
  return <GrantsStart />;
}
