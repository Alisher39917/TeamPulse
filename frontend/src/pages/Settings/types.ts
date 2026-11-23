export type Criteria = Record<"jira"|"github"|"slack"|"clickup", {
  enabled: boolean; [key: string]: boolean | number | null;
}>;
export type CriteriaSchema = Record<"jira"|"github"|"slack"|"clickup",
  Array<{ key: string; label: string; op: ">=" | "<="; default: number }>>;

export type Target = {
  id: string; platform: string; variable: string; target: number;
  frequency: "daily"|"weekly"|"biweekly"|"monthly"|"quarterly";
  direction: "min"|"max";
};
export type TargetsSchema = { frequencies: string[]; metrics: Record<string, { key: string; label: string }[]> };