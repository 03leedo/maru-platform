import type { Metadata } from "next";
import { Privacy } from "../../components/grants/Public.tsx";

export const metadata: Metadata = { title: "개인정보 처리 안내 · 마루" };

export default function Page() {
  return <Privacy />;
}
