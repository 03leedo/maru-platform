import type { Metadata } from "next";
import { PublicFront } from "../../components/AppFront.tsx";

export const metadata: Metadata = { title: "앱 · 마루" };

export default function Page() {
  return <PublicFront />;
}
