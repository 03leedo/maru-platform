import type { Metadata } from "next";
import { InvitePage } from "../../components/console/People.tsx";

export const metadata: Metadata = { title: "초대 받기 · 마루", robots: { index: false } };

export default function Page() {
  return <InvitePage />;
}
