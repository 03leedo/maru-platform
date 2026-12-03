import type { Metadata } from "next";
import { ConsoleManagers } from "../../../components/console/People.tsx";

export const metadata: Metadata = { title: "내 관리자 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleManagers />;
}
