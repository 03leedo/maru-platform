import type { Metadata } from "next";
import { MyFront } from "../../../components/AppFront.tsx";

export const metadata: Metadata = { title: "내 앱 · 마루", robots: { index: false } };

export default function Page() {
  return <MyFront />;
}
