import type { Metadata } from "next";
import { MyAlerts } from "../../../components/grants/Mine.tsx";

export const metadata: Metadata = { title: "알림함 · 마루", robots: { index: false } };

export default function Page() {
  return <MyAlerts />;
}
