// 백엔드 GET /api/apps/<앱>/dashboard 응답 (src/noticedelta/web/dashboard.py)

export type Width = "full" | "half";
type Base<T extends string, D> = { type: T; title: string; width: Width; data: D };
type Link = { item_id: string; title: string; url: string | null };

export type Block =
  | Base<"metric", { value: number; label: string }>
  | Base<"deadlines", { field: string; label: string; rows: (Link & { value: string; days_left: number })[] }>
  | Base<"changes", { rows: (Link & { at: string; paragraphs: number;
      fields: { name: string; label: string; before: string; after: string }[] })[] }>
  | Base<"items", { columns: { name: string; label: string }[]; rows: (Link & { values: string[] })[] }>
  | Base<"alerts_trend", { days: number[]; labels: string[] }>
  | Base<"sources", { available: false } | { available: true; ok: number; total: number; last: string | null;
      rows: { id: string; name: string; cells: string[] }[] }>
  | Base<"search", Record<string, never>>;

export type Dashboard = {
  app: { id: string; title: string; version: number };
  dashboard: { title: string } | null;
  generated_at: string;
  enabled_version: number | null;
  preview: boolean;
  demo?: boolean;
  blocks: Block[];
};

export type Hit = { item_id: string; title: string; text: string; where: string; url: string | null; source: string };
