import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { http } from "../../../gui/src/lib/http";
import * as api from "../../../gui/src/lib/api";
import * as dialogs from "../../../gui/src/lib/dialogs";

const { pageMounts, configRequest } = vi.hoisted(() => ({
  pageMounts: vi.fn(),
  configRequest: vi.fn(),
}));
vi.mock("../../../gui/src/lib/api", () => ({
  getWhoAmI: async () => ({
    authenticated: true,
    user: { id: 1, email: "test@example.com", roles: ["admin"] },
  }),
  getBranding: async () => ({}),
  getAdminSettings: async () => ({}),
  getMenu: async () => ({
    static_menu: [],
    dynamic_menu: [
      {
        id: 1,
        name: "Receiving",
        children: [{ id: 2, name: "Planning tools", children: [], pages: [
          { name: "planning_skills_matrix", alias: "Skills matrix" },
        ] }],
        pages: [
          { name: "purchase_orders", alias: "Purchase Orders" },
          { name: "receipts", alias: "Receipts" },
        ],
      },
    ],
  }),
  getPageConfig: configRequest,
  searchGlobalSources: async () => ({ data: [] }),
}));
vi.mock("../../../gui/src/modules/AdminApp", () => ({ default: () => null }));
vi.mock("../../../gui/src/modules/PageEditorPopover", () => ({
  default: ({ initialConfig }: any) => (
    <div data-editor={initialConfig.page.name} data-first-widget={initialConfig.config.dashboard?.widgets[0]?.page}>
      {initialConfig.page.type} editor
    </div>
  ),
}));
vi.mock("../../../gui/src/modules/Login", () => ({ default: () => null }));
vi.mock("../../../gui/src/modules/ChangePasswordModal", () => ({
  default: () => null,
}));
vi.mock("../../../gui/src/components/AccountMenu", () => ({
  default: ({ onDesignModeChange }: any) => (
    <button onClick={() => onDesignModeChange(true)}>Enter Design mode</button>
  ),
}));
vi.mock("../../../gui/src/modules/DynamicForm", () => ({
  default: ({ pageName }: any) => <div data-page={pageName}>Purchase order form</div>,
}));
vi.mock("../../../gui/src/modules/DynamicTable", () => ({
  default: function TestTable({ pageName, urlParams, onParamsChange, refreshToken }: any) {
    React.useEffect(() => {
      pageMounts(pageName);
    }, []);
    if (urlParams.has("invalid")) throw new Error("Invalid page parameters");
    return (
      <div data-page={pageName} data-refresh={refreshToken}>
        <span>{pageName} rows</span>
        <button
          onClick={() =>
            onParamsChange(new URLSearchParams("view=4&filters=open"))
          }
        >
          Restore default view
        </button>
        <output>{urlParams.toString()}</output>
      </div>
    );
  },
}));
vi.mock("../../../gui/src/modules/ProcessFlowViewer", () => ({
  default: ({ onOpenHandset }: any) => <button onClick={() => onOpenHandset({ label: "Receive Purchase Order", processKey: "inbound.receive_purchase_order" })}>Receive Purchase Order</button>,
}));
vi.mock("../../../gui/src/modules/HandsetProcessHandoff", () => ({
  default: ({ step, onOpenHandset }: any) => <button onClick={() => onOpenHandset(42)}>Open handset for {step.label}</button>,
}));
vi.mock("../../../gui/src/modules/VirtualHandset", () => ({
  default: ({ pendingInstallId }: any) => <div data-handset-install={pendingInstallId}>Handset is open</div>,
}));
import App from "../../../gui/src/modules/App";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let container: HTMLDivElement;
let root: Root;

const config = (name: string) => ({
  page: { name, alias: name, type: "Table" },
  config: {},
});
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
}
async function click(label: string) {
  const button = Array.from(container.querySelectorAll("button")).find(
    (b) => b.textContent === label,
  );
  expect(button).toBeDefined();
  await act(async () => {
    button!.click();
  });
  await settle();
}
async function start() {
  await act(async () => {
    root.render(<App />);
  });
  await settle();
}
beforeEach(() => {
  window.history.replaceState(null, "", "/ui#/pages/purchase_orders");
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
  }));
  vi.stubGlobal("scrollTo", vi.fn());
  configRequest
    .mockReset()
    .mockImplementation(async (name: string) => config(name));
  pageMounts.mockClear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => {
    root.unmount();
  });
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("dynamic page navigation", () => {
  it.each([
    ["/ui#/pages/purchase_orders", "Purchase Orders - Warehouse Together"],
    ["/ui#/handset", "Virtual Handset - Warehouse Together"],
  ])("names the browser tab after the page at %s", async (url, title) => {
    window.history.replaceState(null, "", url);
    await start();
    expect(document.title).toBe(title);
  });

  it("shows only the product name in the browser tab before sign-in", async () => {
    vi.spyOn(api, "getWhoAmI").mockResolvedValue({ authenticated: false } as any);
    window.history.replaceState(null, "", "/ui");
    await start();
    expect(document.title).toBe("Warehouse Together");
  });

  it("expands both ancestor folders for a bookmarked nested page", async () => {
    window.history.replaceState(null, "", "/ui#/pages/planning_skills_matrix");
    await start();
    const nav = container.querySelector('nav[aria-label="Primary navigation"]')!;
    expect(nav.textContent).toContain("Skills matrix");
    for (const label of ["Receiving", "Planning tools"]) {
      const folder = Array.from(nav.querySelectorAll("button")).find(button => button.textContent === label);
      expect(folder?.getAttribute("aria-expanded")).toBe("true");
    }
  });

  it("refreshes the filtered table from the header without remounting it", async () => {
    await start();
    await click("Restore default view");
    const table = container.querySelector('[data-page="purchase_orders"]')!;
    const refresh = container.querySelector<HTMLButtonElement>('[aria-label="Refresh page"]')!;
    expect(refresh.textContent).toBe("");
    expect(refresh.nextElementSibling?.getAttribute("title")).toBe("Open Virtual Handset");
    const previous = table.getAttribute("data-refresh");
    const hash = window.location.hash;
    await act(async () => refresh.click());
    expect(table.getAttribute("data-refresh")).not.toBe(previous);
    expect(window.location.hash).toBe(hash);
    expect(table.querySelector("output")?.textContent).toBe("view=4&filters=open");
    expect(pageMounts).toHaveBeenCalledTimes(1);
  });

  it("uses one dashboard heading and refreshes widgets from the shared header", async () => {
    configRequest.mockImplementation(async (name: string) => ({
      page: { name, alias: "Control", type: "dashboard" },
      config: { header: { title: "Control" }, dashboard: { refresh: 60, widgets: [{ page: "orders" }] } },
    }));
    const get = vi.spyOn(http, "get").mockResolvedValue({ widgets: {} });
    await start();
    await settle();
    // The dashboard code loads on demand, which takes longer on a busy computer.
    for (let i = 0; i < 100 && !get.mock.calls.length; i++) await settle();
    expect(container.querySelector("main h1")?.textContent).toBe("Control");
    expect(container.querySelector("main h2")).toBeNull();
    expect(container.querySelector("main")?.textContent).not.toMatch(/Updated |Every 60s|Refresh/);
    expect(get).toHaveBeenCalledTimes(1);
    const refresh = container.querySelector<HTMLButtonElement>('[aria-label="Refresh page"]')!;
    let finish!: () => void;
    get.mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ widgets: {} });
    }));
    await act(async () => refresh.click());
    expect(refresh.disabled).toBe(true);
    expect(get).toHaveBeenCalledTimes(2);
    await act(async () => finish());
    expect(refresh.disabled).toBe(false);
  });

  it("keeps the draft when cancelling navigation and passes its order to Configure page", async () => {
    configRequest.mockImplementation(async (name: string) => ({
      page: { name, alias: "Control", type: "dashboard" },
      version: { id: 7, version: "v7" },
      config: { dashboard: { widgets: [{ page: "orders" }, { page: "tasks" }] } },
    }));
    vi.spyOn(http, "get").mockResolvedValue({ widgets: {} });
    await start();
    await click("Enter Design mode");
    await act(async () => {
      container.querySelector('[aria-label="Move orders"]')!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      );
    });
    await click("Receipts");
    const prompt = dialogs.dialogStore.getSnapshot();
    expect(prompt?.cancelLabel).toBe("Keep editing");
    await act(async () => dialogs.dialogStore.finish(prompt!, false));
    expect(window.location.hash).toBe("#/pages/purchase_orders");
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[aria-label="Configure page"]')!.click();
    });
    expect(container.querySelector("[data-editor]")?.getAttribute("data-first-widget")).toBe("tasks");
  });

  it("allows a form refresh to be cancelled before restarting the page", async () => {
    configRequest.mockImplementation(async (name: string) => ({
      ...config(name), page: { ...config(name).page, type: "NewForm" },
    }));
    const confirm = vi.spyOn(dialogs, "confirmDialog").mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    await start();
    const form = container.querySelector('[data-page="purchase_orders"]');
    const refresh = container.querySelector<HTMLButtonElement>('[aria-label="Refresh page"]')!;
    await act(async () => refresh.click());
    expect(confirm).toHaveBeenCalledOnce();
    expect(container.querySelector('[data-page="purchase_orders"]')).toBe(form);
    await act(async () => refresh.click());
    await settle();
    expect(container.querySelector('[data-page="purchase_orders"]')).not.toBe(form);
    expect(container.textContent).toContain("Purchase order form");
  });

  it("shows and removes sidebar links immediately when a folder is toggled repeatedly", async () => {
    await start();
    const nav = container.querySelector('nav[aria-label="Primary navigation"]')!;
    const folder = Array.from(nav.querySelectorAll("button")).find(b => b.textContent === "Receiving")!;
    for (let i = 0; i < 4; i++) {
      expect(folder.getAttribute("aria-expanded")).toBe("true");
      expect(nav.textContent).toContain("Purchase Orders");
      expect(nav.textContent).toContain("Receipts");
      await act(async () => { folder.click(); });
      expect(folder.getAttribute("aria-expanded")).toBe("false");
      expect(nav.textContent).not.toContain("Purchase Orders");
      await act(async () => { folder.click(); });
    }
    await click("Receipts");
    expect(window.location.hash).toBe("#/pages/receipts");
  });

  it("renders configured guidance on a full page and replaces it on navigation", async () => {
    configRequest.mockImplementation(async (name: string) => ({
      ...config(name), config: { header: { header_text: `${name} instructions` } },
    }));
    localStorage.setItem("wms:page-descriptions:1", "shown");
    await start();
    expect(container.textContent).toContain("purchase_orders instructions");
    await click("Receipts");
    await settle();
    await settle();
    expect(container.textContent).toContain("receipts instructions");
    expect(container.textContent).not.toContain("purchase_orders instructions");
    localStorage.clear();
  });

  it("connects a process-flow handset step to the existing virtual handset launch", async () => {
    configRequest.mockImplementation(async (name: string) => ({
      ...config(name), page: { ...config(name).page, type: "process_flow" },
    }));
    await start();
    await click("Receive Purchase Order");
    expect(container.textContent).toContain("Open handset for Receive Purchase Order");
    await click("Open handset for Receive Purchase Order");
    expect(container.querySelector('[data-handset-install="42"]')).not.toBeNull();
    expect(container.textContent).not.toContain("Open handset for Receive Purchase Order");
  });

  it("opens the form editor after following a legacy leading-slash page link", async () => {
    await start();
    await click("Enter Design mode");
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[aria-label="Configure page"]')!.click();
    });
    expect(container.querySelector('[data-editor="purchase_orders"]')).not.toBeNull();

    let resolveDestination!: (value: any) => void;
    configRequest.mockImplementation(() => new Promise(resolve => { resolveDestination = resolve; }));
    await act(async () => {
      window.location.hash = "#/pages//create_po?view=none&show_views=false";
    });
    await settle();
    expect(container.querySelector('[data-editor]')).toBeNull();
    expect(container.querySelector('[aria-label="Configure page"]')).toBeNull();
    expect(configRequest).toHaveBeenLastCalledWith("create_po", new URLSearchParams("view=none&show_views=false"));

    await act(async () => {
      resolveDestination({ page: { name: "create_po", alias: "Create PO", type: "NewForm" }, config: {} });
    });
    await settle();
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[aria-label="Configure page"]')!.click();
    });
    expect(container.querySelector('[data-editor="create_po"]')?.textContent).toBe("NewForm editor");
  });

  it("keeps the loaded table mounted while restoring a view and reloading its configuration", async () => {
    await start();
    const table = container.querySelector('[data-page="purchase_orders"]');
    expect(table).not.toBeNull();
    let resolveConfig!: (value: any) => void;
    configRequest.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveConfig = resolve;
        }),
    );
    await click("Restore default view");
    expect(container.querySelector('[data-page="purchase_orders"]')).toBe(
      table,
    );
    await act(async () => {
      resolveConfig(config("purchase_orders"));
    });
    expect(container.querySelector('[data-page="purchase_orders"]')).toBe(
      table,
    );
    expect(
      pageMounts.mock.calls.filter(([name]) => name === "purchase_orders"),
    ).toHaveLength(1);
    expect(configRequest).toHaveBeenCalledTimes(2);
  });

  it("keeps the same table instance when its menu link is clicked again", async () => {
    await start();
    await click("Restore default view");
    const table = container.querySelector('[data-page="purchase_orders"]');
    await click("Purchase Orders");
    expect(container.querySelector('[data-page="purchase_orders"]')).toBe(
      table,
    );
    const calls = configRequest.mock.calls.length;
    await click("Purchase Orders");
    expect(configRequest).toHaveBeenCalledTimes(calls);
  });

  it("recovers from a render error when page parameters are corrected", async () => {
    await start();
    const errorLog = vi.spyOn(console, "error").mockImplementation(() => {});
    await act(async () => {
      window.location.hash = "#/pages/purchase_orders?invalid=true";
    });
    await settle();
    expect(container.textContent).toContain("Invalid page parameters");
    await act(async () => {
      window.location.hash = "#/pages/purchase_orders";
    });
    await settle();
    expect(
      container.querySelector('[data-page="purchase_orders"]'),
    ).not.toBeNull();
    errorLog.mockRestore();
  });

  it("loads a different page and supports browser back navigation", async () => {
    await start();
    await click("Receipts");
    expect(container.querySelector('[data-page="receipts"]')).not.toBeNull();
    // PageTransition retains the previous page until two animation frames have elapsed.
    await vi.waitFor(async () => {
      await settle();
      expect(container.querySelector('[data-page="purchase_orders"]')).toBeNull();
    });
    await act(async () => {
      window.history.back();
      await new Promise((resolve) => setTimeout(resolve, 30));
    });
    await settle();
    expect(
      container.querySelector('[data-page="purchase_orders"]'),
    ).not.toBeNull();
  });
});

it('retains the previous page during navigation and ignores its late URL updates', async () => {
  await start();
  const previous = container.querySelector('[data-page="purchase_orders"]')!;
  let resolveDestination!: (value: any) => void;
  configRequest.mockImplementation(() => new Promise(resolve => { resolveDestination = resolve; }));
  await click('Receipts');
  expect(container.querySelector('[data-page="purchase_orders"]')).toBe(previous);
  expect(previous.closest<HTMLElement>('[data-page-transition]')!.style.visibility).toBe('');
  expect(previous.closest('[inert]')).not.toBeNull();
  // Simulate a late saved-view effect from the retained page.
  await act(async () => { previous.querySelector('button')!.click(); });
  expect(window.location.hash).toBe('#/pages/receipts');
  await act(async () => { resolveDestination(config('receipts')); });
  await settle();
  await settle();
  expect(container.querySelector('[data-page="purchase_orders"]')).toBeNull();
  expect(container.querySelector('[data-page="receipts"]')).not.toBeNull();
});
