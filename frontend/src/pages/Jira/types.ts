export type IssueRef = { summary: string; key: string; updated: string };
export type AssigneeStat = {
  todo: IssueRef[]; inprogress: IssueRef[]; done: IssueRef[]; blocked: IssueRef[];
  total: number; bugs: number; story_points: number; overdue: number;
  high_priority: number; logged_hours: number; remaining_hours: number;
};

export type JiraData = {
  dates_array: string[]; tasks_per_date: number[];
  assignee_stats: Record<string, AssigneeStat>;
  status_counts: Record<string, number>;
  unassigned_count: number; issue_types: Record<string, number>;
  avg_cycle_time: number;
  total_tasks: number; total_done: number; total_in_progress: number; total_overdue: number;
  task_progress: {
    total: number; completed: number; in_progress: number; todo: number;
    cancelled: number; completion_pct: number; remaining: number;
    completed_per_employee: Record<string, number>; issue_types: Record<string, number>;
  };
  sprint_progress: {
    sprints: Array<{ sprint: string; committed: number; completed: number; carryover: number;
      completion_pct: number; planned_sp: number; delivered_sp: number; velocity: number }>;
    burndown: { dates: string[]; remaining: number[] };
  };
  timeliness: {
    on_time: number; late: number; overdue_open: number; upcoming_deadlines: number;
    avg_completion_days: number; avg_days_overdue: number; compliance_rate: number;
  };
  productivity: {
    sp_assigned: number; sp_completed: number; sp_remaining: number;
    bugs_resolved: number; features_delivered: number;
    avg_cycle_time: number; avg_lead_time: number; work_per_week: Record<string, number>;
  };
  quality: {
    blocked: number; open_bugs: number; high_priority: number; escalated: number;
    waiting_review: number; avg_bug_resolution_days: number;
  };
  workload: {
    unassigned: number; imbalance_score: number;
    unassigned_summary: { total: number; done: number; in_progress: number; blocked: number; story_points: number };
    per_employee: Record<string, AssigneeStat>;
  };
  workflow: { started: number; in_review: number; completed: number; update_frequency: Record<string, number> };
  project_contribution: Record<string, Record<string, { tasks: number; sp: number; done: number }>>;
};