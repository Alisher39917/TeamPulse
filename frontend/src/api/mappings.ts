// Place at: src/api/mappings.ts  (same folder as endpoints.ts and client.ts)
import { call } from "./client";
import {
  jiraProjects as _jiraProjects, ghRepos, slackChannels as _slackChannels,
  getClickUpWorkspaces, getClickUpSpaces, getClickUpProjects,
} from "./endpoints";

export type Mapping = {
  id?: number;
  name: string;
  jiraKey: string;
  githubRepo: string;
  slackChannel: string;
  clickupWorkspace: string;
  clickupSpace: string;
  clickupProject: string;
};

export type Option = { value: string; label: string };

const OAUTH = "__oauth__"; // backend swaps this marker for the stored OAuth token

// Turns a successful call() result into another shape and passes errors through untouched.
const map = <A, B>(r: any, fn: (d: A) => B): any => (r.ok ? { ...r, data: fn(r.data) } : r);

/* ---- saved mappings (database) ---- */
export const listMappings = () => call<{ mappings: Mapping[] }>("/mappings", undefined, "GET");
export const saveMapping = (m: Mapping) => call<{ mapping: Mapping }>("/mappings", m as any);
export const deleteMapping = (id: number) => call<{ deleted: number }>("/mappings/delete", { id });

/* ---- live dropdown options (reuse the wrappers already in endpoints.ts) ---- */
export const jiraProjects = async () =>
  map(await _jiraProjects({ jiraEmail: OAUTH, jiraToken: OAUTH, jiraDomain: OAUTH }),
    (d: any) => d.projects.map((p: any) => ({ value: p.key, label: `${p.name} (${p.key})` })) as Option[]);

export const githubRepos = async () =>
  map(await ghRepos(OAUTH),
    (d: any) => d.repos.map((r: string) => ({ value: r, label: r })) as Option[]);

export const slackChannels = async () =>
  map(await _slackChannels(OAUTH),
    (d: any) => d.channels.map((c: any) => ({ value: c.id, label: `${c.is_private ? "🔒" : "#"}${c.name}` })) as Option[]);

export const clickupWorkspaces = async () =>
  map(await getClickUpWorkspaces(OAUTH),
    (d: any) => d.workspaces.map((w: any) => ({ value: String(w.id), label: w.name })) as Option[]);

export const clickupSpaces = async (workspace: string) =>
  map(await getClickUpSpaces(OAUTH, workspace),
    (d: any) => d.spaces.map((s: any) => ({ value: String(s.id), label: s.name })) as Option[]);

export const clickupProjects = async (space: string) =>
  map(await getClickUpProjects(OAUTH, space),
    (d: any) => d.projects.map((p: any) => ({ value: String(p.id), label: p.type ? `${p.name} (${p.type})` : p.name })) as Option[]);
