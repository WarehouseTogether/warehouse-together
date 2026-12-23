import { describe, expect, it } from "vitest";

import { summarizeTablePagination } from "../../../gui/src/lib/tablePagination";

describe("table pagination summary", () => {
  it("uses a stable first page and zero-based record range for an empty result", () => {
    expect(summarizeTablePagination(0, 0, 20)).toEqual({
      pageCount: 1,
      currentPage: 1,
      rangeStart: 0,
      rangeEnd: 0,
      canPrevious: false,
      canNext: false,
    });
  });

  it("keeps an empty result stable even when stale URL state requested a later page", () => {
    expect(summarizeTablePagination(0, 8, 20)).toMatchObject({
      pageCount: 1,
      currentPage: 1,
      rangeStart: 0,
      rangeEnd: 0,
      canPrevious: false,
      canNext: false,
    });
  });
});
