import type { Metadata } from "next";
import { ConsoleApprovals } from "../../../components/console/Approvals.tsx";

export const metadata: Metadata = { title: "승인함 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleApprovals />;
}
