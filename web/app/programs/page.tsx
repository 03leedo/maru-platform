import type { Metadata } from "next";
import { ProgramPage } from "../../components/grants/Public.tsx";

export const metadata: Metadata = { title: "사업 · 마루" };

export default function Page() {
  return <ProgramPage />;
}
