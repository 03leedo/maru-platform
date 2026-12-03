import type { Metadata } from "next";
import { ConsoleManage } from "../../../components/console/People.tsx";

export const metadata: Metadata = { title: "내가 맡은 사람 · 마루 콘솔", robots: { index: false } };

export default function Page() {
  return <ConsoleManage />;
}
