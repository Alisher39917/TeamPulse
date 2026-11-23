import { describe, it, expect, vi, beforeEach } from "vitest";

vi.mock("../src/api/client", async () => {
  const actual = await vi.importActual<any>("../src/api/client");
  return { ...actual, http: { post: vi.fn(), get: vi.fn(), defaults: { headers: { common: {} } } } };
});

import { http } from "../src/api/client";
import { overviewData, overviewCompare, overviewBackfill, jiraNotifications } from "../src/api/endpoints";

const ok = (data: any) => ({ data });
const fail = (status: number, error: string) => {
  const e: any = new Error(error); e.response = { status, data: { error } }; return Promise.reject(e);
};

describe("endpoints", () => {
  beforeEach(() => vi.clearAllMocks());

  it("overviewData passes days", async () => {
    (http.post as any).mockResolvedValue(ok({ has_data: false }));
    const r = await overviewData({ days: 30 });
    expect(http.post).toHaveBeenCalledWith("/overview/data", { days: 30 });
    expect(r.ok).toBe(true);
  });

  it("overviewCompare passes preset", async () => {
    (http.post as any).mockResolvedValue(ok({ has_data: true }));
    await overviewCompare({ period: "weekly", metric: "activity" });
    expect(http.post).toHaveBeenCalledWith("/overview/compare", expect.objectContaining({ period: "weekly" }));
  });

  it("401 becomes a friendly error", async () => {
    (http.post as any).mockRejectedValue(fail(401, "x"));
    const r = await overviewBackfill({ days: 5 });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.error).toMatch(/Unauthorized/);
  });

  it("jiraNotifications passes through the shape", async () => {
    (http.post as any).mockResolvedValue(ok({ notifications: [{ id: "T-1" }] }));
    const r = await jiraNotifications({ project: "X" });
    expect(r.ok && r.data.notifications[0].id).toBe("T-1");
  });
});