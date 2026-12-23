import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { downloadFrom, getTableExportLayouts } = vi.hoisted(() => ({
  downloadFrom: vi.fn(),
  getTableExportLayouts: vi.fn(),
}));
vi.mock("../../../gui/src/lib/download", () => ({
  downloadFrom,
  saveFile: vi.fn(),
}));
vi.mock("../../../gui/src/lib/api", async (original) => ({
  ...(await original<typeof import("../../../gui/src/lib/api")>()),
  getTableExportLayouts,
}));

import TableDownload from "../../../gui/src/modules/TableDownload";
(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let container: HTMLDivElement;
const onError = vi.fn();

const press = async (name: string) => {
  const button = [...container.querySelectorAll("button")].find(
    (item) =>
      item.textContent === name || item.getAttribute("aria-label") === name,
  );
  await act(async () => button!.click());
};

beforeEach(async () => {
  getTableExportLayouts.mockResolvedValue([
    { id: 7, name: "For the customer", file_format: "csv" },
  ]);
  downloadFrom.mockResolvedValue(undefined);
  container = document.createElement("div");
  root = createRoot(container);
  await act(async () =>
    root.render(
      <TableDownload
        pageName="orders"
        getParams={() => ({
          start: 20,
          length: 20,
          search: "ann",
          filters: '{"a":1}',
        })}
        getColumns={() => ["id", "status"]}
        onError={onError}
      />,
    ),
  );
});

afterEach(() => {
  act(() => root.unmount());
  vi.clearAllMocks();
});

describe("TableDownload", () => {
  it("downloads what is on screen, or with a layout set up for the page", async () => {
    await press("Download");
    await press("Excel");
    const url = new URL(downloadFrom.mock.lastCall![0], "http://x");
    expect(url.pathname).toBe("/pages/orders/table/export");
    expect(Object.fromEntries(url.searchParams)).toMatchObject({
      format: "xlsx",
      search: "ann",
      filters: '{"a":1}',
      columns: "id,status",
    });
    await press("Download");
    await press("For the customer");
    expect(downloadFrom.mock.lastCall![0]).toContain("layout=7");
  });

  it("says why a download was refused", async () => {
    downloadFrom.mockRejectedValue(
      new Error("Filter the table to 50,000 or fewer"),
    );
    await press("Download");
    await press("CSV");
    expect(onError).toHaveBeenCalledWith("Filter the table to 50,000 or fewer");
  });
});
