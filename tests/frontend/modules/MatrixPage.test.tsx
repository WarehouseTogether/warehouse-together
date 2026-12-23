import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import MatrixPage from "../../../gui/src/modules/MatrixPage";
import type { PageConfig } from "../../../gui/src/lib/api";
import { dialogStore } from "../../../gui/src/lib/dialogs";

const { get, post, showFlash, refreshData, openOverlay } = vi.hoisted(() => ({
  openOverlay: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
  showFlash: vi.fn(),
  refreshData: vi.fn(),
}));
vi.mock("../../../gui/src/lib/http", () => ({
  http: { get, post },
  HttpError: class extends Error {},
}));
vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({
    openOverlay,
    showFlash,
    refreshData,
    refreshToken: 0,
    dataRefreshToken: 0,
  }),
}));
(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.requestAnimationFrame ||= ((callback: FrameRequestCallback) =>
  setTimeout(callback, 0)) as any;

let root: Root;
let host: HTMLDivElement;

const cell = (
  row_key: string,
  row_title: string,
  col_key: string,
  value: number | null,
  extra = {},
) => ({
  row_key,
  row_title,
  col_key,
  col_title: col_key.toUpperCase(),
  value,
  ...extra,
});

function numberPage(): PageConfig {
  return {
    page: {
      id: 1,
      folder_id: 1,
      name: "forecast",
      alias: "Forecast",
      type: "matrix",
    },
    version: { id: 1, version: "v1" },
    config: {
      parameters: { version_id: { type: "string" } },
      matrix: {
        cell: { type: "number", min: 0 },
        show_totals: true,
        row_heading: "Type",
      },
    },
  } as any;
}

beforeEach(() => {
  vi.clearAllMocks();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  get.mockResolvedValue({
    truncated: false,
    cells: [
      cell("ALL", "All", "d1", null),
      cell("ALL", "All", "d2", null),
      cell("A", "Alpha", "d1", 30, { parent_key: "ALL" }),
      cell("A", "Alpha", "d2", 5, { parent_key: "ALL" }),
      cell("B", "Beta", "d1", 10, { parent_key: "ALL" }),
      cell("B", "Beta", "d2", 5, { parent_key: "ALL" }),
      cell("REF", "Reference", "d1", 99, { editable: false }),
      cell("REF", "Reference", "d2", 98, { editable: false }),
    ],
  });
  post.mockResolvedValue({ status: "ok", saved: 2, message: "Forecast saved" });
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function render(config = numberPage()) {
  await act(async () =>
    root.render(
      <MatrixPage
        pageName="forecast"
        urlParams={new URLSearchParams("version_id=V1")}
        pageConfig={config}
      />,
    ),
  );
}

const saveButton = () =>
  [...host.querySelectorAll("button")].find((button) =>
    button.textContent!.startsWith("Save"),
  )!;
const input = (label: string) =>
  host.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;

async function type(label: string, text: string, key = "Enter") {
  const target = input(label);
  await act(async () => target.focus());
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  )!.set!;
  await act(async () => {
    setter.call(target, text);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () =>
    target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true })),
  );
  await act(async () => new Promise((resolve) => setTimeout(resolve, 5)));
}

it("loads with the page parameters and shows parent sums, row totals and read-only rows", async () => {
  await render();
  expect(get.mock.calls[0][0]).toBe("/gui/page/forecast/matrix?version_id=V1");
  expect(input("All D1").value).toBe("40");
  const rows = [...host.querySelectorAll("tbody tr")].map(
    (row) => row.textContent,
  );
  expect(rows[1]).toContain("35"); // Alpha total
  expect(input("Reference D1")).toBeNull();
  expect(host.textContent).toContain("Reference");
});

it("spreads a typed total in proportion and saves only the child cells", async () => {
  await render();
  await type("All D1", "80");
  expect(input("Alpha D1").value).toBe("60");
  expect(input("Beta D1").value).toBe("20");
  expect(saveButton().textContent).toBe("Save 2 changes");

  const save = saveButton();
  await act(async () => save.click());
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][0]).toBe(
    "/gui/page/forecast/matrix/save?version_id=V1",
  );
  expect(post.mock.calls[0][1]).toEqual({
    cells: [
      { row_key: "A", col_key: "d1", value: 60 },
      { row_key: "B", col_key: "d1", value: 20 },
    ],
  });
  expect(showFlash).toHaveBeenCalledWith("Forecast saved");
  expect(get).toHaveBeenCalledTimes(2);
});

it("does not write a cell back when it is only focused and left", async () => {
  await render();
  await type("All D1", "80");
  // Enter moved focus to Alpha D1; leaving it untouched must keep the spread value.
  await act(async () => input("Alpha D1").blur());
  expect(input("Alpha D1").value).toBe("60");
  await type("Beta D1", "-5");
  expect(showFlash).toHaveBeenCalledWith("Values must be at least 0", "error");
  expect(input("Beta D1").value).toBe("20");
});

it("discards changes and does not save an edit set back to its value", async () => {
  await render();
  await type("Alpha D2", "9");
  expect(saveButton().textContent).toBe("Save 1 change");
  await type("Alpha D2", "5");
  expect(saveButton().textContent).toBe("Save");
  expect(saveButton().disabled).toBe(true);
  await type("Beta D2", "7");
  const discard = [...host.querySelectorAll("button")].find(
    (button) => button.textContent === "Discard",
  )!;
  await act(async () => discard.click());
  expect(input("Beta D2").value).toBe("5");
});

it("shows filters without headings: a switch for short option lists and lookups with an any option", async () => {
  const config = numberPage();
  (config.config as any).parameters = {
    buckets: {
      type: "string",
      label: "Show by",
      sort_order: 2,
      default: "day",
      options: [
        { value: "day", label: "Day" },
        { value: "hour", label: "Hour" },
      ],
    },
    department: {
      type: "string",
      label: "Department",
      sort_order: 1,
      lookup_source: "labour_departments",
    },
    day: { type: "date", label: "Day", sort_order: 3 },
  };
  get.mockImplementation((url: string) =>
    url.startsWith("/api/lookups")
      ? Promise.resolve({ options: [{ value: "IN", label: "Inbound" }] })
      : Promise.resolve({ truncated: false, cells: [] }),
  );
  await render(config);
  expect(host.querySelector("label")).toBeNull();
  const toolbar = host.querySelector("[data-table-toolbar]")!;
  const controls = [
    ...toolbar.querySelectorAll('select, [role="group"], input'),
  ].map((control) => control.getAttribute("aria-label"));
  expect(controls).toEqual(["Department", "Show by", "Day"]);
  expect(
    host.querySelector('select[aria-label="Department"] option')!.textContent,
  ).toBe("Any department");
  const pressed = [...host.querySelectorAll('[role="group"] button')].map(
    (button) => [button.textContent, button.getAttribute("aria-pressed")],
  );
  expect(pressed).toEqual([
    ["Day", "true"],
    ["Hour", "false"],
  ]);
  await act(async () =>
    (
      host.querySelector(
        '[role="group"] button:last-child',
      ) as HTMLButtonElement
    ).click(),
  );
  expect(window.location.hash).toContain("buckets=hour");
});

it("edits select cells by option and shows saved values by label", async () => {
  get.mockResolvedValue({
    truncated: false,
    cells: [cell("W1", "Priya", "pick", 4), cell("W1", "Priya", "pack", 0)],
  });
  const config = numberPage();
  (config.config as any).matrix = {
    cell: {
      type: "select",
      options: [
        { value: 0, label: "—" },
        { value: 1, label: "1 Trainee" },
        { value: 4, label: "4 Trainer" },
      ],
    },
  };
  await render(config);
  const select = host.querySelector<HTMLSelectElement>(
    'select[aria-label="Priya PACK"]',
  )!;
  expect(
    host.querySelector<HTMLSelectElement>('select[aria-label="Priya PICK"]')!
      .value,
  ).toBe("4");
  const setter = Object.getOwnPropertyDescriptor(
    HTMLSelectElement.prototype,
    "value",
  )!.set!;
  await act(async () => {
    setter.call(select, "1");
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(select.closest("td")!.className).toContain("bg-amber-100");
  const save = saveButton();
  await act(async () => save.click());
  expect(post.mock.calls[0][1]).toEqual({
    cells: [{ row_key: "W1", col_key: "pack", value: 1 }],
  });
});

it("renders configured skill levels from the page lookup", async () => {
  get.mockImplementation(async (url: string) =>
    url.startsWith("/api/lookups/")
      ? { data: [{ id: 3, name: "3 · Experienced" }] }
      : { cells: [cell("1", "Sam", "pick", 3)], truncated: false },
  );
  const config = numberPage();
  (config.config as any).matrix.cell = {
    type: "select",
    options: [{ value: 0, label: "Untrained" }],
    lookup_source: "planning_levels",
  };
  await render(config);
  const select = host.querySelector("select")!;
  expect([...select.options].map(option => option.text)).toEqual(["Untrained", "3 · Experienced"]);
  expect(select.value).toBe("3");
});

it("opens a configured matrix toolbar link in a modal", async () => {
  const page = numberPage();
  page.config.matrix.buttons = {
    generate: { title: "Generate week", link: { link_page: "planning_generate", open_mode: "modal" } },
  };
  await render(page);
  const button = Array.from(host.querySelectorAll("button")).find(b => b.textContent === "Generate week")!;
  await act(async () => button.click());
  expect(openOverlay).toHaveBeenCalledWith(expect.objectContaining({ page: "planning_generate", mode: "modal" }));
});

it("refuses decimals in whole-number cells and ambiguous commas, and accepts thousands", async () => {
  await render();
  await type("Beta D1", "10.5");
  expect(showFlash).toHaveBeenLastCalledWith("Enter whole numbers only", "error");
  await type("Beta D1", "1,5");
  expect(showFlash).toHaveBeenLastCalledWith('"1,5" is not a number', "error");
  expect(input("Beta D1").value).toBe("10");
  expect(saveButton().disabled).toBe(true);
  await type("Beta D1", "1,200");
  expect(input("Beta D1").value).toBe("1,200");
});

it("asks before a filter change discards edits, and shows the old filter again when kept", async () => {
  const config = numberPage();
  (config.config as any).parameters = { day: { type: "date", label: "Day", default: "2026-12-22" } };
  window.history.replaceState(null, "", "#/pages/forecast");
  await render(config);
  expect(get.mock.calls[0][0]).toContain("day=2026-12-22");
  await type("Alpha D2", "9");
  await act(async () => host.querySelector<HTMLButtonElement>('[title="Next day"]')!.click());
  expect(dialogStore.getSnapshot()!.message).toBe("Discard 1 unsaved change?");
  await act(async () => dialogStore.finish(dialogStore.getSnapshot()!, false));
  expect(window.location.hash).toBe("#/pages/forecast");
  expect(input("Alpha D2").value).toBe("9");
  await act(async () => host.querySelector<HTMLButtonElement>('[title="Next day"]')!.click());
  await act(async () => dialogStore.finish(dialogStore.getSnapshot()!, true));
  expect(window.location.hash).toContain("day=2026-12-23");
  expect(saveButton().disabled).toBe(true);
});

it("does not select a cell that has already lost focus", async () => {
  await render();
  const first = input("Alpha D1");
  const select = vi.spyOn(first, "select");
  await act(async () => {
    first.focus();
    input("Beta D1").focus();
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
  expect(select).not.toHaveBeenCalled();
});
