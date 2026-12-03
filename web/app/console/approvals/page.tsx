import type { Metadata } from "next";
import { Legacy } from "../../../components/console/Legacy.tsx";

export const metadata: Metadata = { title: "승인함 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <Legacy where="approvals" title="승인함" rest="/approvals" what="승인함" />;
}
