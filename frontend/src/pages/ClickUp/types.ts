// Fields marked (may) are read optimistically; the adapter below tolerates their absence.
export type ClickUpMember = {
  id?: string;
  name: string;
  created?: number;
  completed?: number;
  open_now?: number;
  overdue_now?: number;
  blocked_now?: number;
  // (may) — only if your api_clickup_data emits them
  stale_now?: number;
  unassigned_now?: number;
  completion_rate?: number;
  avg_cycle_days?: number;
  time_spent_hours?: number;
  time_estimated_hours?: number;
  chat_messages?: number;
  chat_replies?: number;
  chat_channels?: number;
};

export type ClickUpBundle = {
  members: ClickUpMember[];
  // (may) — bundle-level metadata that our UI optionally reads
  workspace?: { id?: string; name?: string };
  space?: { id?: string; name?: string };
  project?: { id?: string; name?: string };
  totals?: Record<string, number>;
};