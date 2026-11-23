// Place at: src/api/db.ts
import { call, httpRoot } from "./client";

export type DbTable = { name: string; rows: number; columns: number };
export type DbRows = {
  table: string; columns: string[]; rows: string[][]; total: number;
  limit: number; offset: number; hidden_columns: string[];
};

export const dbTables = () => call<{ tables: DbTable[] }>("/settings/db/tables", undefined, "GET");
export const dbRows = (b: { table: string; limit: number; offset: number; search?: string; order?: "asc" | "desc" }) =>
  call<DbRows>("/settings/db/rows", b as any);

/** One table as CSV, or (no argument) the whole database as a ZIP of CSVs. */
export async function dbExport(table?: string): Promise<Blob> {
  const res = await httpRoot.get(table ? "/api/settings/db/export" : "/api/settings/db/export-all", {
    params: table ? { table } : undefined, responseType: "blob",
  });
  return res.data as Blob;
}
