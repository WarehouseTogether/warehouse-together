import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const childState = vi.hoisted(() => ({ nextFormInstance: 0 }));

vi.mock("../../../gui/src/lib/api", () => ({
  getPageConfig: vi.fn(),
  loadFormData: vi.fn(),
}));

vi.mock("../../../gui/src/modules/DynamicForm", () => ({
  default: (props: any) => {
    const [instance] = React.useState(() => ++childState.nextFormInstance);
    return (
      <div
        data-testid="child-form"
        data-instance={instance}
        data-layout={props.fieldLayout}
        data-full-width={props.fullWidth ? "true" : "false"}
        data-page={props.pageName}
        data-params={props.urlParams.toString()}
      >
        <button
          type="button"
          onClick={() => props.onActionSuccess({ status: "ok" })}
        >
          Simulate success
        </button>
        <button type="button">Simulate error</button>
      </div>
    );
  },
}));

vi.mock("../../../gui/src/modules/DynamicTable", () => ({
  default: (props: any) => (
    <div
      data-testid="child-table"
      data-page={props.pageName}
      data-params={props.urlParams.toString()}
      data-refresh={props.refreshToken}
      data-actions={
        Object.keys(props.configOverride.config.elements.table.buttons).length
      }
    />
  ),
}));

import {
  getPageConfig,
  loadFormData,
  type PageConfig,
} from "../../../gui/src/lib/api";
import { HttpError } from "../../../gui/src/lib/http";
import WorkbenchPage from "../../../gui/src/modules/WorkbenchPage";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const parentConfig: PageConfig = {
  page: {
    id: 100,
    name: "order_lines_workbench",
    alias: "Order Lines Workbench",
    type: "workbench",
    folder_id: 8,
  },
  version: { id: 1, version: "test" },
  config: {
    type: "workbench",
    parameters: { order_id: { type: "string", required: true } },
    workbench: {
      layout: {
        desktop: "rows",
        form_width: "medium",
        section_style: "flat",
        form_content_width: "full",
        show_section_headers: false,
      },
      validation: {
        source: "form_load",
        child: "form",
        field: "txt_order_id",
        matches_parent_parameter: "order_id",
        message: "Order was not found or can no longer be changed.",
      },
      form: {
        page: "add_orderline",
        title: "Add a Line",
        parameters: { order_id: { type: "url_param", value: "order_id" } },
      },
      table: {
        page: "order_lines",
        title: "Lines on this Order",
        parameters: { Order_ID: { type: "url_param", value: "order_id" } },
        show_actions: false,
      },
    },
  },
};

const formConfig: PageConfig = {
  page: {
    id: 94,
    name: "add_orderline",
    alias: "Add Order Line",
    type: "NewForm",
    folder_id: 8,
  },
  version: { id: 2, version: "test" },
  config: {
    type: "Form",
    load_sql: "select id from orders where id = :order_id",
    form_structure: [
      { name: "txt_order_id", type: "text", autoPopulateColumn: "id" },
    ],
  },
};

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
    elements: { table: { columns: {}, buttons: { add: {} } } },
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
    await Promise.resolve();
  });
};

function renderWorkbench(params = "order_id=ORD-42") {
  act(() => {
    root?.render(
      <WorkbenchPage
        pageName="order_lines_workbench"
        urlParams={new URLSearchParams(params)}
        pageConfig={parentConfig}
      />,
    );
  });
}

beforeEach(() => {
  childState.nextFormInstance = 0;
  vi.mocked(getPageConfig).mockImplementation(async (pageName) => {
    if (pageName === "add_orderline") return formConfig;
    if (pageName === "order_lines") return tableConfig;
    throw new Error(`Unexpected page ${pageName}`);
  });
  vi.mocked(loadFormData).mockResolvedValue({
    values: { txt_order_id: "ORD-42" },
    autocomplete_texts: {},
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

describe("configured workbench composition", () => {
  it("maps parent params into child pages and keeps their page identities authoritative", async () => {
    renderWorkbench();
    await flushEffects();

    const form = container?.querySelector(
      '[data-testid="child-form"]',
    ) as HTMLElement;
    const table = container?.querySelector(
      '[data-testid="child-table"]',
    ) as HTMLElement;
    expect(form.dataset.page).toBe("add_orderline");
    expect(form.dataset.layout).toBe("stacked");
    expect(form.dataset.fullWidth).toBe("true");
    expect(form.dataset.params).toBe("order_id=ORD-42");
    expect(table.dataset.page).toBe("order_lines");
    expect(table.dataset.params).toBe("Order_ID=ORD-42");
    expect(table.dataset.actions).toBe("0");
    expect(loadFormData).toHaveBeenCalledWith(
      "add_orderline",
      expect.any(URLSearchParams),
    );
    expect(getPageConfig).toHaveBeenCalledWith(
      "add_orderline",
      expect.any(URLSearchParams),
    );
    expect(getPageConfig).toHaveBeenCalledWith(
      "order_lines",
      expect.any(URLSearchParams),
    );
  });

  it("refreshes the table and remounts the form only after success", async () => {
    renderWorkbench();
    await flushEffects();

    const initialForm = container?.querySelector(
      '[data-testid="child-form"]',
    ) as HTMLElement;
    const initialTable = container?.querySelector(
      '[data-testid="child-table"]',
    ) as HTMLElement;
    expect(initialForm.dataset.instance).toBe("1");
    expect(initialTable.dataset.refresh).toBe("0");

    const errorButton = Array.from(
      container?.querySelectorAll("button") || [],
    ).find((button) => button.textContent === "Simulate error");
    act(() =>
      errorButton?.dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );
    expect(
      (container?.querySelector('[data-testid="child-form"]') as HTMLElement)
        .dataset.instance,
    ).toBe("1");
    expect(
      (container?.querySelector('[data-testid="child-table"]') as HTMLElement)
        .dataset.refresh,
    ).toBe("0");

    const successButton = Array.from(
      container?.querySelectorAll("button") || [],
    ).find((button) => button.textContent === "Simulate success");
    act(() =>
      successButton?.dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );

    expect(
      (container?.querySelector('[data-testid="child-form"]') as HTMLElement)
        .dataset.instance,
    ).toBe("2");
    expect(
      (container?.querySelector('[data-testid="child-table"]') as HTMLElement)
        .dataset.refresh,
    ).toBe("1");
    expect(container?.textContent).not.toContain(
      "The form is ready for the next line.",
    );
  });

  it("renders the form across the top and the table below in the rows layout", async () => {
    renderWorkbench();
    await flushEffects();

    const workbench = container?.querySelector(
      "[data-workbench]",
    ) as HTMLElement;
    expect(workbench.dataset.desktopLayout).toBe("rows");
    expect(workbench.dataset.sectionStyle).toBe("flat");
    expect(workbench.dataset.formContentWidth).toBe("full");
    expect(workbench.dataset.showSectionHeaders).toBe("false");
    expect(workbench.className).toContain("grid-cols-1");
    expect(workbench.className).not.toContain("xl:grid-cols-");
    expect(
      workbench.querySelectorAll("[data-workbench-section-header]"),
    ).toHaveLength(0);
    expect(workbench.textContent).not.toContain("Add a Line");
    expect(workbench.textContent).not.toContain("Lines on this Order");
    expect(workbench.querySelectorAll("section")[0]?.className).not.toContain(
      "border-slate-200",
    );
    expect(
      workbench.querySelectorAll("[data-workbench-section-body]")[0]?.className,
    ).not.toContain("p-3");
  });

  it("fails closed when either child is unavailable", async () => {
    vi.mocked(getPageConfig).mockImplementation(async (pageName) => {
      if (pageName === "add_orderline") return formConfig;
      throw new HttpError(403, "Permission denied", {
        error: "Permission denied",
      });
    });

    renderWorkbench();
    await flushEffects();

    expect(container?.textContent).toContain(
      "You do not have permission to use child page 'order_lines'.",
    );
    expect(container?.querySelector('[data-testid="child-table"]')).toBeNull();
    expect(container?.querySelector('[data-testid="child-form"]')).toBeNull();
    expect(loadFormData).not.toHaveBeenCalled();
  });

  it("fails closed before mounting children when the parent is missing or ineligible", async () => {
    vi.mocked(loadFormData).mockResolvedValue({
      values: {},
      autocomplete_texts: {},
    });

    renderWorkbench();
    await flushEffects();

    expect(container?.textContent).toContain(
      "Order was not found or can no longer be changed.",
    );
    expect(container?.querySelector('[data-testid="child-form"]')).toBeNull();
    expect(container?.querySelector('[data-testid="child-table"]')).toBeNull();
    expect(vi.mocked(loadFormData).mock.calls[0]?.[1]?.toString()).toBe(
      "order_id=ORD-42",
    );
  });

  it("rejects a missing parent parameter before loading child configuration", async () => {
    renderWorkbench("");
    await flushEffects();

    expect(container?.textContent).toContain(
      "Missing required parameter: order_id",
    );
    expect(getPageConfig).not.toHaveBeenCalled();
    expect(loadFormData).not.toHaveBeenCalled();
    expect(container?.querySelector('[data-testid="child-form"]')).toBeNull();
    expect(container?.querySelector('[data-testid="child-table"]')).toBeNull();
  });
});
