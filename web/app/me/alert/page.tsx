import type { Metadata } from "next";
import { AlertEvidence } from "../../../components/grants/Mine.tsx";

export const metadata: Metadata = { title: "알림 근거 · 마루", robots: { index: false } };

export default function Page() {
  return <AlertEvidence />;
}
