import type { ClickUpBundle, ClickUpMember } from "./types";

/**
 * The ClickUp backend module (`api_clickup_data`) is not part of the project files
 * reviewed by this frontend. Rather than break when it evolves, this adapter:
 *   1. Accepts `{members:[...]}` (the shape `_snapshot_clickup` and
 *      `api_overview_clickup_snapshot` already consume — this is the contract).
 *   2. Falls back to `{users:[...]}`, `{data:{members:[...]}}`, or a bare array.
 *   3. Drops the "unassigned" pseudo-member and any member with an empty name.
 *   4. Coerces every known numeric field to `number | undefined` so the UI can
 *      render "—" instead of `undefined` or `NaN`.
 */
export function normalizeClickUpBundle(raw: any): ClickUpBundle {
  const arr: any[] =
    Array.isArray(raw) ? raw :
    Array.isArray(raw?.members) ? raw.members :
    Array.isArray(raw?.users) ? raw.users :
    Array.isArray(raw?.data?.members) ? raw.data.members :
    [];

  const n = (v: any): number | undefined =>
    typeof v === "number" && Number.isFinite(v) ? v : undefined;

  const members: ClickUpMember[] = arr
    .filter((m) => m && typeof m.name === "string" && m.name.trim() && m.id !== "unassigned")
    .map((m) => ({
      id: typeof m.id === "string" ? m.id : undefined,
      name: m.name,
      created: n(m.created),
      completed: n(m.completed),
      open_now: n(m.open_now),
      overdue_now: n(m.overdue_now),
      blocked_now: n(m.blocked_now),
      stale_now: n(m.stale_now),
      unassigned_now: n(m.unassigned_now),
      completion_rate: n(m.completion_rate),
      avg_cycle_days: n(m.avg_cycle_days),
      time_spent_hours: n(m.time_spent_hours),
      time_estimated_hours: n(m.time_estimated_hours),
      chat_messages: n(m.chat_messages),
      chat_replies: n(m.chat_replies),
      chat_channels: n(m.chat_channels),
    }));

  return {
    members,
    workspace: raw?.workspace,
    space: raw?.space,
    project: raw?.project,
    totals: raw?.totals,
  };
}