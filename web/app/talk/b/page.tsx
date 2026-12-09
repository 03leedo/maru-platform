import type { Metadata } from "next";
import { DeckB } from "../../../components/talk-b/DeckB.tsx";

export const metadata: Metadata = { title: "발표 B · 마루", robots: { index: false } };

export default function Page() {
  return <DeckB />;
}
