import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { refreshData, showFlash } = vi.hoisted(() => ({
  refreshData: vi.fn(),
  showFlash: vi.fn(),
}));

vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({
    openOverlay: vi.fn(),
    closeAllOverlays: vi.fn(),
    dataRefreshToken: 0,
    refreshData,
    showFlash,
  }),
}));

vi.mock("../../../gui/src/lib/api", () => ({
  createTableView: vi.fn(),
  deleteTableView: vi.fn(),
  executePageButtonAction: vi.fn(),
  getPageConfig: vi.fn(),
  getTableData: vi.fn(),
  listTableViews: vi.fn(),
  updateTableView: vi.fn(),
}));

import {
  createTableView,
  executePageButtonAction,
  getPageConfig,
  getTableData,
  listTableViews,
  updateTableView,
  type TableViewSummary,
  type PageConfig,
} from "../../../gui/src/lib/api";
import { AppDialogs } from "../../../gui/src/components/core/AppDialogs";
import DynamicTable from "../../../gui/src/modules/DynamicTable";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const tableConfig: PageConfig = {
  page: {
    id: 49,
    name: "order_lines",
    alias: "Order Lines",
    type: "Table",
    folder_id: 8,
  },
  version: { id: 3, version: "test" },
  config: {
    type: "Table",
    elements: {
      table: {
        columns: {
          product_id: {
            title: "Product",
            visible: true,
            sort_order: 1,
          },
        },
        buttons: {},
      },
    },
  },
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flushEffects = async () => {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
};

beforeEach(() => {
  vi.mocked(getPageConfig).mockResolvedValue(tableConfig);
  vi.mocked(getTableData).mockResolvedValue({
    draw: 1,
    recordsTotal: 50,
    recordsFiltered: 50,
    data: [{ product_id: "SKU-001" }],
  });
  vi.mocked(listTableViews).mockResolvedValue({
    views: [],
    default_view_id: null,
    capabilities: { can_create_global: false },
  });

  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  root = null;
  container = null;
  vi.clearAllMocks();
});

describe("DynamicTable saved views", () => {
  const savedView: TableViewSummary = {
    id: 20,
    name: "All orders",
    scope: "USER",
    owner_user_id: 1,
    owner_label: "Test user",
    is_default: false,
    state: {},
    can_edit: true,
    can_delete: true,
  };

  const button = (name: string) =>
    Array.from(container!.querySelectorAll("button")).find(
      (element) => element.textContent?.trim() === name,
    )!;

  const viewMenuButton = () =>
    container!.querySelector<HTMLButtonElement>('button[title="Edit views"]')!;

  const openViewMenu = async () => {
    await act(async () => {
      viewMenuButton().click();
    });
  };

  const openPanel = async (name: string) => {
    await openViewMenu();
    await act(async () => button(name).click());
  };

  const setViewName = async (value: string) => {
    const input = container!.querySelector<HTMLInputElement>(
      'input[placeholder="e.g. Open Orders"]',
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };

  const productCheckbox = () =>
    Array.from(container!.querySelectorAll("label"))
      .find((label) => label.textContent?.trim() === "Product")!
      .querySelector<HTMLInputElement>('input[type="checkbox"]')!;

  beforeEach(() => {
    vi.mocked(listTableViews).mockResolvedValue({
      views: [savedView],
      default_view_id: 20,
      capabilities: { can_create_global: false },
    });
  });

  it.each(["view=20", "view=default", "page=2&view=20"])(
    "restores %s without navigating again or resetting pagination",
    async (query) => {
      const onParamsChange = vi.fn();
      act(() =>
        root!.render(
          <DynamicTable
            pageName="order_lines"
            urlParams={new URLSearchParams(query)}
            onParamsChange={onParamsChange}
          />,
        ),
      );
      await flushEffects();
      expect(container!.querySelector<HTMLSelectElement>("select")?.value).toBe(
        "20",
      );
      expect(onParamsChange).not.toHaveBeenCalled();
      if (query.includes("page=2"))
        expect(container!.textContent).toContain("Page 2 of 3");
    },
  );

  it("keeps column changes in the create-view draft until saving", async () => {
    const onParamsChange = vi.fn();
    vi.mocked(createTableView).mockResolvedValue({
      views: [
        {
          ...savedView,
          name: "Product hidden",
          state: { hidden_columns: ["product_id"] },
        },
      ],
      default_view_id: null,
      capabilities: { can_create_global: false },
    });
    act(() =>
      root!.render(
        <DynamicTable
          pageName="order_lines"
          urlParams={new URLSearchParams("view=none")}
          onParamsChange={onParamsChange}
        />,
      ),
    );
    await flushEffects();
    await openPanel("Create New View");
    await setViewName("Product hidden");
    await act(async () => productCheckbox().click());
    expect(onParamsChange).not.toHaveBeenCalled();
    expect(
      container!.querySelector<HTMLInputElement>(
        'input[placeholder="e.g. Open Orders"]',
      )!.value,
    ).toBe("Product hidden");
    await act(async () => button("Save New").click());
    expect(createTableView).toHaveBeenCalledWith(
      "order_lines",
      expect.objectContaining({
        name: "Product hidden",
        state: expect.objectContaining({ hidden_columns: ["product_id"] }),
      }),
    );
    expect(onParamsChange).toHaveBeenCalledOnce();
    expect(onParamsChange.mock.calls[0][0].get("hidden_columns")).toBe(
      '["product_id"]',
    );
  });

  it("discards unsaved column changes when closing the view panel", async () => {
    const onParamsChange = vi.fn();
    act(() =>
      root!.render(
        <DynamicTable
          pageName="order_lines"
          urlParams={new URLSearchParams("view=none")}
          onParamsChange={onParamsChange}
        />,
      ),
    );
    await flushEffects();
    await openPanel("Create New View");
    await act(async () => productCheckbox().click());
    await act(async () => button("Close").click());
    await openPanel("Create New View");
    expect(productCheckbox().checked).toBe(true);
    expect(onParamsChange).not.toHaveBeenCalled();
  });

  it("keeps the selected view editable while changing its columns", async () => {
    vi.mocked(updateTableView).mockResolvedValue({
      views: [{ ...savedView, state: { hidden_columns: ["product_id"] } }],
      default_view_id: 20,
      capabilities: { can_create_global: false },
    });
    act(() =>
      root!.render(
        <DynamicTable
          pageName="order_lines"
          urlParams={new URLSearchParams("view=20")}
        />,
      ),
    );
    await flushEffects();
    await openPanel("Manage Current View");
    await act(async () => productCheckbox().click());
    expect(button("Update")).toBeDefined();
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith(
      "order_lines",
      20,
      expect.objectContaining({
        state: expect.objectContaining({ hidden_columns: ["product_id"] }),
      }),
    );
  });

  // Recreate the table on URL changes, as page navigation can do in the app.
  const renderNavigatingTable = async (query = "view=20") => {
    const navigate = vi.fn();
    function TablePage() {
      const [params, setParams] = React.useState(new URLSearchParams(query));
      return <DynamicTable key={params.toString()} pageName="order_lines" urlParams={params}
        onParamsChange={(next) => { navigate(next); setParams(next); }} />;
    }
    act(() => root!.render(<><TablePage /><AppDialogs /></>));
    await flushEffects();
    return navigate;
  };

  const changeProductFilter = async (submit: "Apply" | "Enter" = "Apply") => {
    await act(async () => button("Filter").click());
    const input = container!.querySelector<HTMLInputElement>('input[placeholder="Value"]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "SKU-002");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => {
      if (submit === "Enter") input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      else button("Apply").click();
    });
    await flushEffects();
  };

  it.each(["Apply", "Enter"] as const)("updates the same saved view after applying filters with %s", async (submit) => {
    const navigate = await renderNavigatingTable("view=20&page=2&order_id=42");
    await openViewMenu();
    expect(container!.textContent).not.toContain("Unsaved changes");
    expect(button("Save changes")).toBeUndefined();
    expect(button("Reset changes")).toBeUndefined();
    await act(async () => viewMenuButton().click());
    await changeProductFilter(submit);
    expect(container!.querySelector<HTMLSelectElement>('select[aria-label="View"]')!.value).toBe("20");
    expect(container!.textContent).not.toContain("Unsaved changes");
    expect(button("Save changes")).toBeUndefined();
    expect(button("Reset changes")).toBeUndefined();
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views (unsaved changes)");
    expect(viewMenuButton().getAttribute("aria-expanded")).toBe("false");
    await openViewMenu();
    expect(container!.textContent).toContain("Unsaved changes");
    expect(viewMenuButton().getAttribute("aria-expanded")).toBe("true");
    expect(button("Reset changes")).toBeDefined();
    const params = navigate.mock.calls.at(-1)![0] as URLSearchParams;
    expect(params.get("view")).toBe("20");
    expect(params.has("page")).toBe(false);
    expect(params.get("order_id")).toBe("42");
    const filters = { product_id: { type: "is-like", value: "SKU-002" } };
    const updated = { views: [{ ...savedView, state: { filters } }], default_view_id: 20,
      capabilities: { can_create_global: false } };
    vi.mocked(updateTableView).mockResolvedValue(updated);
    vi.mocked(listTableViews).mockResolvedValue(updated);
    await act(async () => button("Save changes").click());
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith("order_lines", 20,
      expect.objectContaining({ name: "All orders", state: expect.objectContaining({ filters }) }));
    expect(createTableView).not.toHaveBeenCalled();
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views");
    await openViewMenu();
    expect(container!.textContent).not.toContain("Unsaved changes");
  });

  it.each(["view=20", "view=default"])("can clear the last saved filter and reset or save it for %s", async (query) => {
    const filters = { product_id: { type: "is-like", value: "SKU-001" } };
    vi.mocked(listTableViews).mockResolvedValue({ views: [{ ...savedView, is_default: true, state: { filters } }],
      default_view_id: 20, capabilities: { can_create_global: false } });
    const navigate = await renderNavigatingTable(query);
    expect(container!.querySelector<HTMLSelectElement>('select[aria-label="View"]')!.value).toBe("20");
    await act(async () => button("Filter").click());
    await act(async () => button("Clear").click());
    await flushEffects();
    expect(navigate.mock.calls.at(-1)![0].get("filters")).toBe("{}");
    expect(container!.querySelector<HTMLSelectElement>('select[aria-label="View"]')!.value).toBe("20");
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views (unsaved changes)");
    expect(JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1]!.filters!)).toEqual({});
    await act(async () => button("Next").click());
    await flushEffects();
    expect(navigate.mock.calls.at(-1)![0].get("view")).toBe("20");
    expect(navigate.mock.calls.at(-1)![0].get("filters")).toBe("{}");
    expect(JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1]!.filters!)).toEqual({});
    await openPanel("Reset changes");
    await flushEffects();
    expect(container!.textContent).not.toContain("Unsaved changes");
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views");
    expect(viewMenuButton().getAttribute("aria-expanded")).toBe("false");
    expect(JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1]!.filters!)).toEqual(filters);
    await act(async () => button("Filter").click());
    await act(async () => button("Clear").click());
    await flushEffects();
    vi.mocked(updateTableView).mockResolvedValue({ views: [savedView], default_view_id: 20,
      capabilities: { can_create_global: false } });
    await openPanel("Save changes");
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith("order_lines", 20,
      expect.objectContaining({ state: { hidden_columns: [] } }));
    expect(container!.textContent).not.toContain("Unsaved changes");
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views");
  });

  it("keeps a shared view read-only and allows saving a personal copy", async () => {
    vi.mocked(listTableViews).mockResolvedValue({
      views: [{ ...savedView, scope: "GLOBAL", owner_user_id: null, can_edit: false, can_delete: false }],
      default_view_id: 20, capabilities: { can_create_global: false },
    });
    await renderNavigatingTable();
    await changeProductFilter();
    expect(button("Save as new view")).toBeUndefined();
    await openViewMenu();
    expect(container!.textContent).toContain("Unsaved changes");
    expect(button("Save changes")).toBeUndefined();
    expect(button("Manage Current View").disabled).toBe(true);
    await act(async () => button("Save as new view").click());
    await setViewName("My orders");
    vi.mocked(createTableView).mockResolvedValue({ views: [{ ...savedView, id: 21, name: "My orders" }],
      default_view_id: null, capabilities: { can_create_global: false } });
    await act(async () => button("Save New").click());
    expect(createTableView).toHaveBeenCalledWith("order_lines",
      expect.objectContaining({ name: "My orders", scope: "USER" }));
    expect(updateTableView).not.toHaveBeenCalled();
  });

  it("allows an authorized user to update a global view", async () => {
    const globalView = { ...savedView, scope: "GLOBAL" as const, owner_user_id: null };
    vi.mocked(listTableViews).mockResolvedValue({ views: [globalView], default_view_id: 20,
      capabilities: { can_create_global: true } });
    await renderNavigatingTable();
    await changeProductFilter();
    vi.mocked(updateTableView).mockResolvedValue({ views: [globalView], default_view_id: 20,
      capabilities: { can_create_global: true } });
    await openPanel("Save changes");
    expect(container!.textContent).toContain("Changes to this global view apply to everyone.");
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith("order_lines", 20, expect.objectContaining({ scope: "GLOBAL" }));
  });

  it("preserves the draft if saving is rejected", async () => {
    await renderNavigatingTable();
    await changeProductFilter();

    vi.mocked(updateTableView).mockRejectedValue(new Error("Permission denied"));
    await openPanel("Save changes");
    await act(async () => button("Update").click());
    expect(document.querySelector('[role="dialog"][aria-label="Notice"]')?.textContent).toContain("Permission denied");
    await act(async () => Array.from(document.querySelectorAll("button")).find(button => button.textContent === "OK")!.click());
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views (unsaved changes)");
    expect(button("Update").disabled).toBe(false);
    expect(container!.querySelector<HTMLSelectElement>('select[aria-label="View"]')!.value).toBe("20");
    expect(createTableView).not.toHaveBeenCalled();
  });

  it("keeps the view selected when changing and clearing its saved sort order", async () => {
    vi.mocked(listTableViews).mockResolvedValue({ views: [{ ...savedView,
      state: { sort_column: "product_id", sort_dir: "asc" } }], default_view_id: 20,
      capabilities: { can_create_global: false } });
    const navigate = await renderNavigatingTable();
    const sortHeader = () => container!.querySelector<HTMLElement>("th .cursor-pointer")!;
    await act(async () => sortHeader().click());
    await flushEffects();
    expect(navigate.mock.calls.at(-1)![0].get("sort_dir")).toBe("desc");
    expect(container!.querySelector<HTMLSelectElement>('select[aria-label="View"]')!.value).toBe("20");
    await act(async () => sortHeader().click());
    await flushEffects();
    expect(navigate.mock.calls.at(-1)![0].has("sort_column")).toBe(false);
    expect(navigate.mock.calls.at(-1)![0].get("filters")).toBe("{}");
    expect(viewMenuButton().getAttribute("aria-label")).toBe("Edit views (unsaved changes)");
    vi.mocked(updateTableView).mockResolvedValue({ views: [savedView], default_view_id: 20,
      capabilities: { can_create_global: false } });
    await openPanel("Save changes");
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith("order_lines", 20,
      expect.objectContaining({ state: { hidden_columns: [] } }));
  });
  const changeControl = async (element: HTMLInputElement | HTMLSelectElement, value: string) => {
    await act(async () => {
      const proto = element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(element, value);
      element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
    });
  };

  it.each(["and", "or"] as const)("applies, restores and saves multiple conditions joined with %s", async (operator) => {
    const navigate = await renderNavigatingTable();
    await changeProductFilter();
    await act(async () => button("Filter").click());
    await act(async () => button("Add condition").click());
    expect(button("Apply").disabled).toBe(true);
    await changeControl(container!.querySelector<HTMLSelectElement>('[aria-label="Match conditions"]')!, operator);
    const values = container!.querySelectorAll<HTMLInputElement>('input[placeholder="Value"]');
    expect(values[0].value).toBe("SKU-002");
    await changeControl(values[1], "SKU-003");
    await act(async () => button("Apply").click());
    await flushEffects();
    const columnFilter = { operator, conditions: [
      { type: "is-like", value: "SKU-002" }, { type: "is-like", value: "SKU-003" },
    ] };
    expect(JSON.parse(navigate.mock.calls.at(-1)![0].get("filters")).product_id).toEqual(columnFilter);
    expect(JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1]!.filters!).product_id).toEqual(columnFilter);
    expect(button("Filter").title).toContain(operator.toUpperCase());
    await act(async () => button("Filter").click());
    expect(container!.querySelectorAll('input[placeholder="Value"]')).toHaveLength(2);
    expect(container!.querySelector<HTMLSelectElement>('[aria-label="Match conditions"]')!.value).toBe(operator);
    // Dismiss the popover without changing its applied conditions.
    await act(async () => document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    const updated = { views: [{ ...savedView, state: { filters: { product_id: columnFilter } } }],
      default_view_id: 20, capabilities: { can_create_global: false } };
    vi.mocked(updateTableView).mockResolvedValue(updated);
    vi.mocked(listTableViews).mockResolvedValue(updated);
    await openPanel("Save changes");
    await act(async () => button("Update").click());
    expect(updateTableView).toHaveBeenCalledWith("order_lines", 20,
      expect.objectContaining({ state: expect.objectContaining({ filters: { product_id: columnFilter } }) }));
    await renderNavigatingTable();
    expect(JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1]!.filters!).product_id).toEqual(columnFilter);
    expect(container!.textContent).not.toContain("Unsaved changes");
  });

  it("removes a condition, preserves the remaining rule, and clears the whole filter", async () => {
    const columnFilter = { operator: "or" as const, conditions: [
      { type: "is-like", value: "SKU-001" }, { type: "is-like", value: "SKU-002" },
    ] };
    vi.mocked(listTableViews).mockResolvedValue({ views: [{ ...savedView, state: { filters: { product_id: columnFilter } } }],
      default_view_id: 20, capabilities: { can_create_global: false } });
    const navigate = await renderNavigatingTable();
    await act(async () => button("Filter").click());
    await act(async () => container!.querySelector<HTMLButtonElement>('[aria-label="Remove condition 1"]')!.click());
    expect(container!.querySelector('[aria-label="Match conditions"]')).toBeNull();
    expect(container!.querySelector<HTMLInputElement>('input[placeholder="Value"]')!.value).toBe("SKU-002");
    await act(async () => button("Apply").click());
    await flushEffects();
    expect(JSON.parse(navigate.mock.calls.at(-1)![0].get("filters")).product_id).toEqual(columnFilter.conditions[1]);
    await act(async () => button("Filter").click());
    await act(async () => button("Clear").click());
    await flushEffects();
    expect(JSON.parse(navigate.mock.calls.at(-1)![0].get("filters"))).toEqual({});
  });

  it("does not apply incomplete groups with Enter or retain dismissed draft conditions", async () => {
    const navigate = await renderNavigatingTable();
    await act(async () => button("Filter").click());
    await changeControl(container!.querySelector<HTMLInputElement>('input[placeholder="Value"]')!, "SKU-001");
    await act(async () => button("Add condition").click());
    await act(async () => container!.querySelector<HTMLInputElement>('input[placeholder="Value"]')!
      .dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    expect(navigate).not.toHaveBeenCalled();
    expect(button("Apply").disabled).toBe(true);
    await act(async () => document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    await act(async () => button("Filter").click());
    expect(container!.querySelectorAll('input[placeholder="Value"]')).toHaveLength(1);
    expect(container!.querySelector<HTMLInputElement>('input[placeholder="Value"]')!.value).toBe("");
  });

  it("offers configured status values independently for each condition", async () => {
    const configured = structuredClone(tableConfig);
    Object.assign(configured.config.elements.table.columns.product_id, { display_type: "status", status_values: {
      OPEN: { label: "Open", severity: "success" }, CLOSED: { label: "Closed", severity: "warning" },
    } });
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    const navigate = await renderNavigatingTable();
    await act(async () => button("Filter").click());
    await changeControl(container!.querySelector<HTMLSelectElement>('[aria-label="Status value for product_id"]')!, "OPEN");
    await act(async () => button("Add condition").click());
    await changeControl(container!.querySelectorAll<HTMLSelectElement>('[aria-label="Status value for product_id"]')[1], "CLOSED");
    await changeControl(container!.querySelector<HTMLSelectElement>('[aria-label="Match conditions"]')!, "or");
    await act(async () => button("Apply").click());
    await flushEffects();
    expect(JSON.parse(navigate.mock.calls.at(-1)![0].get("filters")).product_id).toEqual({ operator: "or", conditions: [
      { type: "is-exactly", value: "OPEN" }, { type: "is-exactly", value: "CLOSED" },
    ] });
  });

});

describe("DynamicTable pagination", () => {
  it("stacks its readable summary above a four-column control row on narrow screens", async () => {
    act(() => {
      root?.render(
        <DynamicTable
          pageName="order_lines"
          urlParams={new URLSearchParams("page_size=10")}
        />,
      );
    });
    await flushEffects();

    const footer = container?.querySelector(
      "[data-table-pagination]",
    ) as HTMLElement;
    expect(footer.className).toContain("flex-col");
    expect(footer.className).toContain("sm:flex-row");

    const summary = Array.from(footer.children).find((child) =>
      child.textContent?.startsWith("Showing"),
    ) as HTMLElement;
    expect(summary.textContent).toBe("Showing 1 to 10 of 50 results");
    expect(summary.className).toContain("whitespace-nowrap");

    const controls = summary.nextElementSibling as HTMLElement;
    expect(controls.className).toContain("grid-cols-4");
    expect(controls.className).toContain("sm:flex");
    expect(controls.textContent).toContain("Page 1 of 5");
    expect(
      Array.from(controls.querySelectorAll("button"), (button) =>
        button.textContent?.trim(),
      ),
    ).toEqual(["First", "Previous", "Next", "Last"]);
  });
});

describe("DynamicTable action navigation", () => {
  it("refreshes visible table data after a successful action with no configured refresh", async () => {
    vi.mocked(getPageConfig).mockResolvedValue({
      ...tableConfig,
      config: {
        type: "Table",
        elements: {
          table: {
            columns: {
              id: { title: "ID", visible: false, sort_order: 1 },
              reference: { title: "Reference", visible: true, sort_order: 2 },
            },
            buttons: {
              remove: {
                title: "Remove",
                display_mode: "LINE_SELECTED",
                action: {type: "sql", selection: "single", sql: "delete from outbound_shipments where id = :id"},
              },
            },
          },
        },
      },
    });
    vi.mocked(getTableData).mockResolvedValue({
      draw: 1,
      recordsTotal: 1,
      recordsFiltered: 1,
      data: [{ id: "SHIP-1", reference: "EMPTY-SHIPMENT" }],
    });
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      refresh: "none",
    });

    act(() => {
      root?.render(<DynamicTable pageName="outbound_shipments" />);
    });
    await flushEffects();

    const row = Array.from(container?.querySelectorAll("tbody tr") || []).find(
      (row) => row.textContent?.includes("EMPTY-SHIPMENT"),
    ) as HTMLTableRowElement;
    await act(async () => row.click());
    const button = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.trim() === "Remove",
    ) as HTMLButtonElement;
    await act(async () => button.click());
    await flushEffects();

    expect(refreshData).toHaveBeenCalledOnce();
    expect(showFlash).toHaveBeenCalledWith("Action completed");
    expect(container?.textContent).not.toContain("Action completed");
  });

  it("shows action failures as a global error flash without adding a table banner", async () => {
    vi.mocked(getPageConfig).mockResolvedValue({
      ...tableConfig,
      config: {
        type: "Table",
        elements: {
          table: {
            columns: {
              id: { title: "ID", visible: false, sort_order: 1 },
              reference: { title: "Reference", visible: true, sort_order: 2 },
            },
            buttons: {
              remove: {
                title: "Remove",
                display_mode: "LINE_SELECTED",
                action: {type: "sql", selection: "single", sql: "select 1"},
              },
            },
          },
        },
      },
    });
    vi.mocked(getTableData).mockResolvedValue({
      draw: 1,
      recordsTotal: 1,
      recordsFiltered: 1,
      data: [{ id: "SHIP-1", reference: "SHIPPED-SHIPMENT" }],
    });
    vi.mocked(executePageButtonAction).mockResolvedValue({
      error: "Only open, unshipped outbound shipments can be removed.",
    });

    act(() => {
      root?.render(<DynamicTable pageName="outbound_shipments" />);
    });
    await flushEffects();

    const row = Array.from(container?.querySelectorAll("tbody tr") || []).find(
      (candidate) => candidate.textContent?.includes("SHIPPED-SHIPMENT"),
    ) as HTMLTableRowElement;
    await act(async () => row.click());
    const button = Array.from(container?.querySelectorAll("button") || []).find(
      (candidate) => candidate.textContent?.trim() === "Remove",
    ) as HTMLButtonElement;
    await act(async () => button.click());
    await flushEffects();

    expect(showFlash).toHaveBeenCalledWith(
      "Only open, unshipped outbound shipments can be removed.",
      "error",
    );
    expect(container?.textContent).not.toContain(
      "Only open, unshipped outbound shipments can be removed.",
    );
  });

  it("navigates after close-and-refresh actions opened as a full page", async () => {
    vi.mocked(getPageConfig).mockResolvedValue({
      ...tableConfig,
      config: {
        type: "Table",
        elements: {
          table: {
            columns: {
              id: { title: "ID", visible: false, sort_order: 1 },
              reference: { title: "Reference", visible: true, sort_order: 2 },
            },
            buttons: {
              link: {
                title: "Link to selected slot",
                display_mode: "LINE_SELECTED",
                action: {type: "sql", selection: "single", sql: "select 1"},
              },
            },
          },
        },
      },
    });
    vi.mocked(getTableData).mockResolvedValue({
      draw: 1,
      recordsTotal: 1,
      recordsFiltered: 1,
      data: [{ id: "SHIP-1", reference: "REF-1" }],
    });
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      refresh: "close_and_refresh",
      navigate: {
        page: "inbound_schedule",
        params: { date: "2026-08-22" },
        open_mode: "direct",
      },
    });
    window.location.hash = "#/pages/schedule_existing_inbound_shipment";

    act(() => {
      root?.render(
        <DynamicTable pageName="schedule_existing_inbound_shipment" />,
      );
    });
    await flushEffects();

    const row = Array.from(container?.querySelectorAll("tbody tr") || []).find(
      (row) => row.textContent?.includes("REF-1"),
    ) as HTMLTableRowElement;
    await act(async () => row.click());
    const button = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.trim() === "Link to selected slot",
    ) as HTMLButtonElement;
    await act(async () => button.click());
    await flushEffects();

    expect(window.location.hash).toContain("#/pages/inbound_schedule");
    expect(window.location.hash).toContain("date=2026-08-22");
  });
});

describe("DynamicTable column display types", () => {
  it("formats numbers and dates and renders percentages as progress bars", async () => {
    vi.mocked(getPageConfig).mockResolvedValue({
      ...tableConfig,
      config: {
        type: "Table",
        elements: {
          table: {
            columns: {
              completion: {
                title: "Completion",
                visible: true,
                sort_order: 1,
                type: "numeric",
                display_type: "percentage",
                decimal_places: 1,
              },
              quantity: {
                title: "Quantity",
                visible: true,
                sort_order: 2,
                type: "numeric",
                display_type: "number",
              },
              updated_at: {
                title: "Updated",
                visible: true,
                sort_order: 3,
                type: "timestamp",
                display_type: "datetime",
                date_style: "medium",
                time_style: "short",
              },
            },
            buttons: {},
          },
        },
      },
    });
    vi.mocked(getTableData).mockResolvedValue({
      draw: 1,
      recordsTotal: 1,
      recordsFiltered: 1,
      data: [
        {
          completion: "42.55",
          quantity: "1234.5",
          updated_at: "2026-05-24 21:01:42",
        },
      ],
    });

    act(() => {
      root?.render(<DynamicTable pageName="order_lines" />);
    });
    await flushEffects();

    const progress = container?.querySelector(
      '[role="progressbar"]',
    ) as HTMLElement;
    expect(progress).not.toBeNull();
    expect(progress.getAttribute("aria-valuenow")).toBe("42.55");
    expect((progress.firstElementChild as HTMLElement).style.width).toBe(
      "42.55%",
    );
    expect(container?.textContent).toContain("42.6%");
    expect(container?.textContent).toContain(
      new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(
        1234.5,
      ),
    );

    const expectedDate = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(2026, 4, 24, 21, 1, 42));
    const dateCell = container?.querySelector(
      '[data-column-display-type="datetime"]',
    ) as HTMLElement;
    expect(dateCell.textContent).toBe(expectedDate);
    expect(dateCell.title).toBe("2026-05-24 21:01:42");
  });
});

describe('status presentation', () => {
  it('maps status labels without changing the underlying table data', async () => {
    const configured = JSON.parse(JSON.stringify(tableConfig));
    configured.config.elements.table.columns.product_id.display_type = 'status';
    configured.config.elements.table.columns.product_id.status_values = {
      'SKU-001': { label: 'Needs attention', severity: 'warning' },
    };
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    act(() => root?.render(<DynamicTable pageName="order_lines" />));
    await flushEffects();
    const badge = container?.querySelector('[data-status-severity="warning"]');
    expect(badge?.textContent).toBe('Needs attention');
    expect(badge?.getAttribute('title')).toBe('SKU-001');
    expect(badge?.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true');
  });
});

it('filters an icon-only status using its configured raw value without a lookup', async () => {
  const configured = JSON.parse(JSON.stringify(tableConfig));
  configured.config.elements.table.columns.product_id.display_type = 'status';
  configured.config.elements.table.columns.product_id.status_values = {
    false: { label: 'Inbound allowed', severity: 'success', icon_only: true },
    true: { label: 'Inbound blocked', severity: 'warning' },
  };
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  act(() => root?.render(<DynamicTable pageName="order_lines" />));
  await flushEffects();
  const filter = Array.from(container!.querySelectorAll('button')).find(b => b.textContent === 'Filter')!;
  act(() => filter.click());
  const select = container!.querySelector('[aria-label="Status value for product_id"]') as HTMLSelectElement;
  expect(select).not.toBeNull();
  expect(select.textContent).toContain('Inbound allowed');
  act(() => {
    select.value = 'false';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  const apply = Array.from(container!.querySelectorAll('button')).find(b => b.textContent === 'Apply')!;
  act(() => apply.click());
  await flushEffects();
  const filters = JSON.parse(vi.mocked(getTableData).mock.calls.at(-1)![1].filters as string);
  expect(filters.product_id).toEqual({ type: 'is-exactly', value: 'false' });
});

it('disables table actions based on the selected raw row', async () => {
  const configured = JSON.parse(JSON.stringify(tableConfig));
  configured.config.elements.table.buttons = {
    test: { title: 'Conditional action', display_mode: 'ALWAYS', action: { type: 'sql', sql: 'SELECT 1', selection: 'single' },
      disabled_when: { source: 'row', field: 'product_id', op: 'eq', value: 'SKU-001' }, disabled_reason: 'This item is unavailable' },
  };
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  act(() => root?.render(<DynamicTable pageName="order_lines" />));
  await flushEffects();
  act(() => (container!.querySelector('tbody tr') as HTMLElement).click());
  const button = Array.from(container!.querySelectorAll('button')).find(b => b.textContent === 'Conditional action')!;
  expect(button.disabled).toBe(true);
  expect(button.title).toBe('This item is unavailable');
  act(() => button.click());
  expect(executePageButtonAction).not.toHaveBeenCalled();
});

it('delays table and view loading feedback for one second without delaying results', async () => {
  vi.useFakeTimers();
  try {
    let resolveViews!: (value: Awaited<ReturnType<typeof listTableViews>>) => void;
    let resolveRows!: (value: Awaited<ReturnType<typeof getTableData>>) => void;
    vi.mocked(listTableViews).mockImplementation(() => new Promise(resolve => { resolveViews = resolve; }));
    vi.mocked(getTableData).mockImplementation(() => new Promise(resolve => { resolveRows = resolve; }));
    act(() => root!.render(<DynamicTable pageName="order_lines" />));
    await flushEffects();
    await act(async () => { vi.advanceTimersByTime(999); });
    expect(container!.textContent).not.toContain('Loading views...');
    expect(container!.querySelector('.animate-spin')).toBeNull();
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(container!.textContent).toContain('Loading views...');
    expect(container!.querySelector('.animate-spin')).not.toBeNull();
    await act(async () => {
      resolveViews({ views: [], default_view_id: null, capabilities: { can_create_global: false } });
    });
    await act(async () => {
      resolveRows({ draw: 1, recordsTotal: 1, recordsFiltered: 1, data: [{ product_id: 'READY-NOW' }] });
    });
    expect(container!.textContent).toContain('READY-NOW');
    expect(container!.textContent).not.toContain('Loading views...');
    expect(container!.querySelector('.animate-spin')).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

it('retains the view dropdown during configuration and saved-view refreshes', async () => {
  const view: TableViewSummary = { id: 5, name: 'Open orders', scope: 'USER', owner_user_id: 1, owner_label: 'User', is_default: true, state: {}, can_edit: true, can_delete: true };
  const response = { views: [view, { ...view, id: 6, name: 'Closed orders', is_default: false }], default_view_id: 5, capabilities: { can_create_global: false } };
  vi.mocked(listTableViews).mockResolvedValue(response);
  const params = new URLSearchParams('view=5');
  await act(async () => { root!.render(<DynamicTable pageName="order_lines" urlParams={params} refreshToken={0} />); });
  await flushEffects();
  const dropdown = container!.querySelector<HTMLSelectElement>('select')!;
  expect(dropdown.value).toBe('5');
  const option = dropdown.querySelector('option[value="5"]');
  let resolveViews!: (value: typeof response) => void;
  vi.mocked(listTableViews).mockImplementation(() => new Promise(resolve => { resolveViews = resolve; }));
  await act(async () => { root!.render(<DynamicTable pageName="order_lines" urlParams={params} refreshToken={1} />); });
  await flushEffects();
  expect(container!.querySelector('select')).toBe(dropdown);
  expect(dropdown.querySelector('option[value="5"]')).toBe(option);
  expect(dropdown.value).toBe('5');
  await act(async () => { resolveViews(response); });
  const calls = vi.mocked(listTableViews).mock.calls.length;
  await act(async () => { root!.render(<DynamicTable pageName="order_lines" urlParams={new URLSearchParams('view=5&page=2')} refreshToken={1} />); });
  await flushEffects();
  expect(listTableViews).toHaveBeenCalledTimes(calls);
  expect(dropdown.value).toBe('5');
});

it('uses router configuration and requests rows once with the restored view, then fetches fresh pagination and refresh results', async () => {
  let resolveViews!: (value: Awaited<ReturnType<typeof listTableViews>>) => void;
  vi.mocked(listTableViews).mockImplementation(() => new Promise(resolve => { resolveViews = resolve; }));
  let params = new URLSearchParams();
  const renderTable = (refreshToken = 0) => root!.render(<DynamicTable
    pageName="order_lines" resolvedConfig={tableConfig} urlParams={params} refreshToken={refreshToken}
    onParamsChange={next => { params = next; renderTable(refreshToken); }}
  />);
  await act(async () => { renderTable(); });
  expect(getPageConfig).not.toHaveBeenCalled();
  expect(getTableData).not.toHaveBeenCalled();
  const response = {
    views: [{ id: 5, name: 'Filtered orders', scope: 'USER' as const, owner_user_id: 1, owner_label: 'User', is_default: true,
      state: { sort_column: 'product_id', sort_dir: 'desc' as const, filters: { product_id: { type: 'is-exactly' as const, value: 'SKU-001' } } },
      can_edit: true, can_delete: true }],
    default_view_id: 5, capabilities: { can_create_global: false },
  };
  await act(async () => { resolveViews(response); });
  await flushEffects();
  expect(getTableData).toHaveBeenCalledTimes(1);
  expect(vi.mocked(getTableData).mock.calls[0][1]).toMatchObject({ start: 0, 'order[0][name]': 'product_id', 'order[0][dir]': 'desc' });
  expect(JSON.parse(vi.mocked(getTableData).mock.calls[0][1]!.filters!)).toEqual(response.views[0].state.filters);
  expect(params.get('view')).toBe('5');
  await act(async () => {
    Array.from(container!.querySelectorAll('button')).find(button => button.textContent === 'Next')!.click();
  });
  await flushEffects();
  expect(getTableData).toHaveBeenCalledTimes(2);
  expect(vi.mocked(getTableData).mock.calls[1][1]).toMatchObject({ start: 20 });
  vi.mocked(listTableViews).mockResolvedValue(response);
  await act(async () => { renderTable(1); });
  await flushEffects();
  expect(getTableData).toHaveBeenCalledTimes(3);
});

it('still loads rows when saved views fail to load', async () => {
  const log = vi.spyOn(console, 'error').mockImplementation(() => {});
  try {
    vi.mocked(listTableViews).mockRejectedValue(new Error('Views unavailable'));
    await act(async () => { root!.render(<DynamicTable pageName="order_lines" resolvedConfig={tableConfig} />); });
    await flushEffects();
    expect(getTableData).toHaveBeenCalledTimes(1);
    expect(container!.textContent).toContain('SKU-001');
  } finally { log.mockRestore(); }
});

describe("DynamicTable required record context", () => {
  const requiredConfig = (defaultValue: unknown = "") => ({
    ...tableConfig,
    config: {
      ...tableConfig.config,
      parameters: { Order_ID: { required: true, type: "string", default: defaultValue, description: "Order to display" } },
    },
  });

  it.each(["", "Order_ID=", "Order_ID=%20%20"])("does not query or claim empty rows for missing context: %s", async (params) => {
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={requiredConfig()} urlParams={new URLSearchParams(params)} />));
    await flushEffects();
    expect(getTableData).not.toHaveBeenCalled();
    expect(container?.textContent).toContain("Missing page context");
    expect(container?.textContent).toContain("Order to display");
    expect(container?.textContent).not.toContain("SKU-001");
  });

  it.each(["DEFAULT-ORDER", 0, false])("accepts a nonempty configured default: %s", async (defaultValue) => {
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={requiredConfig(defaultValue)} urlParams={new URLSearchParams()} />));
    await flushEffects();
    expect(getTableData).toHaveBeenCalled();
    expect(container?.textContent).not.toContain("Missing page context");
  });

  it("does not replace an explicitly blank parameter with its default", async () => {
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={requiredConfig("DEFAULT")} urlParams={new URLSearchParams("Order_ID=")} />));
    await flushEffects();
    expect(getTableData).not.toHaveBeenCalled();
    expect(container?.textContent).toContain("Missing page context");
  });

  it("keeps optional parameters optional and permits a genuinely empty query", async () => {
    vi.mocked(getTableData).mockResolvedValue({ data: [], draw: 1, recordsTotal: 0, recordsFiltered: 0 });
    const config = requiredConfig();
    config.config.parameters.Order_ID.required = false;
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={config} urlParams={new URLSearchParams()} />));
    await flushEffects();
    expect(getTableData).toHaveBeenCalled();
    expect(container?.textContent).not.toContain("Missing page context");
  });

  it("hides previous rows when context disappears and recovers when it is supplied", async () => {
    const config = requiredConfig();
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={config} urlParams={new URLSearchParams("Order_ID=FIRST")} />));
    await flushEffects();
    expect(container?.textContent).toContain("SKU-001");
    vi.mocked(getTableData).mockClear();
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={config} urlParams={new URLSearchParams()} />));
    await flushEffects();
    expect(container?.textContent).toContain("Missing page context");
    expect(container?.textContent).not.toContain("SKU-001");
    expect(getTableData).not.toHaveBeenCalled();
    act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={config} urlParams={new URLSearchParams("Order_ID=NEXT")} />));
    await flushEffects();
    expect(getTableData).toHaveBeenCalledWith("order_lines", expect.objectContaining({ Order_ID: "NEXT" }));
    expect(container?.textContent).not.toContain("Missing page context");
  });
});

it("clears an earlier table error only after a successful refresh", async () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.mocked(getTableData).mockRejectedValueOnce(new Error("Temporary query failure"));
  act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={tableConfig} refreshToken={0} />));
  await flushEffects();
  expect(container?.textContent).toContain("Temporary query failure");
  act(() => root?.render(<DynamicTable pageName="order_lines" resolvedConfig={tableConfig} refreshToken={1} />));
  await flushEffects();
  expect(container?.textContent).toContain("SKU-001");
  expect(container?.textContent).not.toContain("Temporary query failure");
  log.mockRestore();
});

describe("live column design", () => {
  const columns = {
    qty: { title: "Quantity", sort_order: 4, type: "int" },
    product_id: { title: "Product", sort_order: 1, link: "product" },
    secret: { title: "Hidden", sort_order: 2, visible: false },
    owner: { title: "Owner", sort_order: 3 },
  }
  const config = {...tableConfig, config:{elements:{table:{columns, sql:"SELECT 1"}}}}
  const editing = {onDraft:vi.fn(), onSaved:vi.fn()}
  const params = new URLSearchParams({hidden_columns:'["owner"]',view:"none"})
  const render = async (design=true) => {
    vi.mocked(getTableData).mockResolvedValue({draw:1,recordsTotal:1,recordsFiltered:1,data:[{product_id:"SKU-1",qty:23}]})
    await act(async()=>root!.render(<DynamicTable pageName="order_lines" resolvedConfig={config} urlParams={params} layoutEditing={design ? editing : undefined}/>))
    await flushEffects()
  }
  const get = (label:string) => container!.querySelector<HTMLButtonElement>(`[aria-label="${label}"]`)!
  const cells = () => Array.from(container!.querySelectorAll("tbody td"),el=>el.textContent)
  const key = (el:HTMLElement,key:string) => act(async()=>{el.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true}))})
  it("renames and moves visible columns without changing data keys, hidden slots or links",async()=>{
    await render(false)
    expect(get("Move column Product")).toBeNull()
    await render()
    expect(cells()).toEqual(["SKU-1","23"])
    const calls=vi.mocked(getTableData).mock.calls.length
    await act(async()=>get("Rename column Product").click())
    const input=container!.querySelector<HTMLInputElement>('input[aria-label="Column title for product_id"]')!
    input.value=" Item "
    await key(input,"Enter")
    expect(get("Filter Item")).not.toBeNull()
    await key(get("Move column Item"),"ArrowRight")
    expect(cells()).toEqual(["23","SKU-1"])
    const table=editing.onDraft.mock.lastCall![0].config.elements.table
    expect(table.sql).toBe("SELECT 1")
    expect(Object.keys(table.columns)).toEqual(Object.keys(columns))
    expect(table.columns).toEqual({...columns,qty:{...columns.qty,sort_order:1},product_id:{...columns.product_id,title:"Item",sort_order:4}})
    expect(getTableData).toHaveBeenCalledTimes(calls)
    await act(async()=>Array.from(container!.querySelectorAll('button')).find(b=>b.textContent?.trim()==="Undo")!.click())
    expect(cells()).toEqual(["SKU-1","23"])
    expect(get("Rename column Item")).not.toBeNull()
    await act(async()=>Array.from(container!.querySelectorAll('button')).find(b=>b.textContent?.trim()==="Discard")!.click())
    expect(get("Rename column Product")).not.toBeNull()
    expect(editing.onDraft).toHaveBeenLastCalledWith(null)
  })
  it("previews a drag, cancels it and commits only on drop",async()=>{
    await render()
    const handle=get("Move column Product")
    const row=handle.closest('tr')!
    row.setPointerCapture=vi.fn()
    Array.from(row.cells).forEach((cell,i)=>vi.spyOn(cell,'getBoundingClientRect').mockReturnValue(new DOMRect(i*150,0,150,40)))
    const pointer=async(el:HTMLElement,type:string,x:number)=>act(async()=>{
      const e=new MouseEvent(type,{clientX:x,bubbles:true,button:0})
      Object.defineProperty(e,"isPrimary",{value:true})
      el.dispatchEvent(e)
    })
    await pointer(handle,"pointerdown",10)
    await pointer(row,"pointermove",170)
    expect(cells()).toEqual(["23","SKU-1"])
    expect(editing.onDraft).not.toHaveBeenCalled()
    await pointer(row,"pointercancel",170)
    expect(cells()).toEqual(["SKU-1","23"])
    await pointer(handle,"pointerdown",10)
    await pointer(row,"pointermove",170)
    await pointer(row,"pointerup",170)
    expect(editing.onDraft).toHaveBeenCalledOnce()
    expect(cells()).toEqual(["23","SKU-1"])
  })
})

it('previews both location lock booleans on the base table and restores the original on undo', async () => {
  const original = structuredClone(tableConfig)
  original.page.name = 'location_locks'
  original.config.elements.table.columns = {in_lock:{title:'IN lock',type:'bool'},out_lock:{title:'OUT lock',type:'bool'}}
  const draft = structuredClone(original)
  for (const key of ['in_lock','out_lock']) {
    Object.assign(draft.config.elements.table.columns[key], {display_type:'status',status_values:{
      true:{label:'Locked',severity:'danger'},false:{label:'Unlocked',severity:'success'},
    }})
  }
  vi.mocked(getTableData).mockResolvedValue({draw:1,recordsTotal:1,recordsFiltered:1,data:[{in_lock:true,out_lock:false}]})
  const render = async (page:PageConfig) => {
    act(()=>root?.render(<DynamicTable pageName="location_locks" resolvedConfig={page} layoutEditing={{paused:true,onSaved:vi.fn(),onDraft:vi.fn()}}/>))
    await flushEffects()
  }
  await render(original)
  await render(draft)
  expect(container?.querySelector('[data-preview-column="in_lock"] [data-status-severity="danger"]')?.textContent).toBe('Locked')
  expect(container?.querySelector('[data-preview-column="out_lock"] [data-status-severity="success"]')?.textContent).toBe('Unlocked')
  await render(original)
  expect(container?.querySelector('[data-status-severity]')).toBeNull()
})
