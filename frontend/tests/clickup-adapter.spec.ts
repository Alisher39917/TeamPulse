import { describe, it, expect } from "vitest";
import { normalizeClickUpBundle } from "../src/pages/ClickUp/adapter";

describe("normalizeClickUpBundle", () => {
  it("accepts {members}", () => {
    const out = normalizeClickUpBundle({ members: [{ id: "u1", name: "A", created: 3, completed: 1, open_now: 2 }] });
    expect(out.members).toHaveLength(1);
    expect(out.members[0].created).toBe(3);
  });
  it("accepts bare array", () => {
    const out = normalizeClickUpBundle([{ name: "A" }, { name: "" }, { id: "unassigned", name: "U" }]);
    expect(out.members.map((m) => m.name)).toEqual(["A"]);
  });
  it("accepts {data:{members}}", () => {
    const out = normalizeClickUpBundle({ data: { members: [{ name: "X", completed: 9 }] } });
    expect(out.members[0].completed).toBe(9);
  });
  it("coerces bogus numbers to undefined", () => {
    const out = normalizeClickUpBundle({ members: [{ name: "A", created: "NaN", completed: null }] });
    expect(out.members[0].created).toBeUndefined();
    expect(out.members[0].completed).toBeUndefined();
  });
  it("returns empty on garbage", () => {
    expect(normalizeClickUpBundle({}).members).toEqual([]);
    expect(normalizeClickUpBundle(null).members).toEqual([]);
  });
});