import type { Metadata } from "next";
import { EditProfile } from "../../../components/grants/Profile.tsx";

export const metadata: Metadata = { title: "내 조건 고치기 · 마루", robots: { index: false } };

export default function Page() {
  return <EditProfile />;
}
