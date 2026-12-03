// 백엔드 콘솔 API 응답 (src/noticedelta/web/console_api.py)
import type { Nav } from "../components/console/Shell.tsx";

export type Item = {
  kind: string; name: string; severity: "hold" | "block" | "info"; go: string;
  text: string; detail: string; before: string | null; after: string | null; href: string; apps: string[];
};

export type Grid = {
  ok: number; total: number; failed: number; overall: string[]; last: string | null;
  rows: { id: string; title: string; cells: string[] }[];
};

export type Budget = {
  today: number; daily: number; ratio: number; period: number;
  shared_today: number | null; shared_daily: number | null; shared_ratio: number | null;
};

export type Card = {
  id: string; title: string; badge: string; current: number | null; latest: number;
  versions: number; drafts: number; mine: number; days: number[];
  status: { sent: number; held: number; runs: number | null; longest_gap_hours: number | null } | null;
  budget: Budget | null;
};

export type Overview = {
  nav: Nav; as_of: string; items: Item[];
  kind_counts: { kind: string; name: string; severity: string; n: number }[];
  sev: { hold: number; block: number; info: number };
  apps: Card[]; waiting: number; grid: Grid | null; has_apps: boolean; alerts_by_day: number[];
  tokens: (Budget & { app_id: string; title: string })[];
  shared: { today: number; daily: number; ratio: number } | null; shared_pct: number;
  deadline: { id: string; what: string; at: string; hours: number } | null;
  quiet: { runs: number | null; sent: number }; warn: number;
};

export type Definition = {
  sources: { id: string; title: string; read: string[]; attachments: boolean }[];
  fields: { name: string; label: string; type: string; from: string; fallback: string | null; guide: string }[];
  subjects: { model: string; attributes: { name: string; label: string; type: string }[] };
  alerts: {
    rules: { on: string; fields: string[]; urgent: string[] }[]; channels: string[];
    hold: { mass_impact: number; min_confidence: number };
  };
};

export type Preview = {
  summary: Record<string, number | string>; against_summary?: Record<string, number | string>;
  missing_cassettes?: number; against_missing?: number;
  diff?: { new: number; gone: number; changed: number; broken_tests: number; fake_new: number; right_new: number };
};

export type AppDetail = {
  nav: Nav; app: Card; sensitivity: string; watchers: number; mine: Item[]; lines: string[];
  definition: Definition; raw: string;
  versions: { version: number; state: "enabled" | "was" | "draft"; created_at: string | null }[];
  a: number | null; b: number | null; asked: boolean; note: string | null;
  changes: { path: string; before: string; after: string }[] | null; changes_total: number;
  result: Preview | null; grid: Grid | null; cap: number;
  dashboard_version: number | null; front_page: boolean; warn: number; shared_pct: number;
};

export type Held = { key: string; kind: string; kind_name: string; changed: number; compared: number };
type Reader = { app_id: string; title: string; read: string[] };

export type Sources = {
  nav: Nav; max_mb: number; grid: Grid | null;
  platform: { id: string; title: string; kind: string; readers: Reader[]; held: Held[]; cells: string[] | null }[];
  sources: {
    id: string; title: string; kind: string; kind_name: string; item: { id: string; title: string };
    drops: { id: string; seq: number; filename: string; rows: number; uploaded_at: string | null; withdrawn: boolean }[];
    readers: Reader[]; held: Held[]; cells: string[] | null;
  }[];
};

export type Manage = {
  nav: Nav; label: string | null;
  rows: { person: string; since: string | null; counts: { group: string; name: string; n: number }[] }[];
};

export type Managers = {
  nav: Nav; links: { app_id: string; manager_id: string; label: string; since: string | null }[];
};

export type ApprovalCard = {
  id: string; tool: string; status: string; status_name: string; what: string; agent: string; session: string;
  reason: string; marks: { mark: string; arg: string }[]; dropped: string[];
  decide_by: string | null; commit_after: string | null; left: number | null;
  arguments: Record<string, unknown>; to: Record<string, unknown>;
  evidence: { at: string | null; tool: string; args?: Record<string, unknown> }[];
};

export type Approvals = {
  nav: Nav; cards: ApprovalCard[];
  deadline: { id: string; what: string; at: string; hours: number } | null;
  sessions: { id: string; agent: string; last_seen_at: string | null; flags: string[] }[];
  done: { id: string; tool: string; requested_at: string | null; status_name: string }[];
};
