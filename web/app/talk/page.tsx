import type { Metadata } from "next";
import { Deck } from "../../components/talk/Deck.tsx";

export const metadata: Metadata = { title: "발표 · 마루", robots: { index: false } };

export default function Page() {
  return <Deck />;
}
