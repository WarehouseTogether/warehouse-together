import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { whoAmI, menuRequest, configRequest, dashboardMounts } = vi.hoisted(
  () => ({
    whoAmI: vi.fn(),
    menuRequest: vi.fn(),
    configRequest: vi.fn(),
    dashboardMounts: vi.fn(),
  }),
);
vi.mock("../../../gui/src/lib/api", () => ({
  getWhoAmI: whoAmI,
  getMenu: menuRequest,
  getPageConfig: configRequest,
  getBranding: async () => ({}),
  getAdminSettings: async () => ({}),
  searchGlobalSources: async () => ({ data: [] }),
}));
vi.mock("../../../gui/src/modules/AdminApp", () => ({ default: () => null }));
vi.mock("../../../gui/src/modules/PageEditorPopover", () => ({
  default: () => null,
}));
vi.mock("../../../gui/src/modules/Login", () => ({
  default: () => <div>Sign in</div>,
}));
vi.mock("../../../gui/src/modules/ChangePasswordModal", () => ({
  default: () => null,
}));
vi.mock("../../../gui/src/components/AccountMenu", () => ({
  default: () => null,
}));
vi.mock("../../../gui/src/modules/OperationsLaunchpad", () => ({
  default: function Dashboard() {
    React.useEffect(() => {
      dashboardMounts();
    }, []);
    return <div>Operations dashboard</div>;
  },
}));
vi.mock("../../../gui/src/modules/DynamicTable", () => ({
  default: ({ pageName }: { pageName: string }) => (
    <div data-page={pageName}>Loaded page</div>
  ),
}));
import App from "../../../gui/src/modules/App";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const menu = {
  static_menu: [],
  dynamic_menu: [
    {
      id: 1,
      name: "Receiving",
      pages: [{ name: "purchase_orders", alias: "Purchase Orders" }],
    },
  ],
};
const user = {
  id: 1,
  email: "test@example.com",
  roles: [],
  default_page: "/ui#/pages/purchase_orders?view=4",
};
let container: HTMLDivElement;
let root: Root;
let pendingMenu: ReturnType<typeof deferred<typeof menu>>;

beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  window.history.replaceState(null, "", "/ui");
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener() {},
    removeEventListener() {},
  }));
  vi.stubGlobal("scrollTo", vi.fn());
  whoAmI.mockReset().mockResolvedValue({ authenticated: true, user });
  pendingMenu = deferred<typeof menu>();
  menuRequest.mockReset().mockReturnValue(pendingMenu.promise);
  configRequest
    .mockReset()
    .mockImplementation(async (name: string) => ({
      page: { name, type: "Table" },
      config: {},
    }));
  dashboardMounts.mockClear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});
async function start() {
  await act(async () => root.render(<App />));
}

describe("initial page resolution", () => {
  it("never mounts the dashboard while the saved homepage and its content load", async () => {
    const pendingConfig = deferred<any>();
    configRequest.mockReturnValue(pendingConfig.promise);
    await start();
    expect(container.textContent).toContain("Loading Warehouse Together");
    expect(dashboardMounts).not.toHaveBeenCalled();

    await act(async () => pendingMenu.resolve(menu));
    expect(window.location.hash).toBe("#/pages/purchase_orders?view=4");
    expect(configRequest).toHaveBeenCalledWith(
      "purchase_orders",
      new URLSearchParams("view=4"),
    );
    expect(dashboardMounts).not.toHaveBeenCalled();

    await act(async () =>
      pendingConfig.resolve({
        page: { name: "purchase_orders", type: "Table" },
        config: {},
      }),
    );
    await vi.waitFor(async () => {
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 10));
      });
      expect(
        container.querySelector('[data-page="purchase_orders"]'),
      ).not.toBeNull();
    });
    expect(dashboardMounts).not.toHaveBeenCalled();
  });

  it.each([null, "/pages/inaccessible", "https://example.com"])(
    "shows the dashboard after resolving fallback %s",
    async (default_page) => {
      whoAmI.mockResolvedValue({
        authenticated: true,
        user: { ...user, default_page },
      });
      await start();
      expect(dashboardMounts).not.toHaveBeenCalled();
      await act(async () => pendingMenu.resolve(menu));
      expect(container.textContent).toContain("Operations dashboard");
      expect(window.location.hash).toBe("");
    },
  );

  it("shows the fallback dashboard if the menu fails instead of staying on the loading screen", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    await start();
    await act(async () => pendingMenu.reject(new Error("Menu unavailable")));
    expect(container.textContent).toContain("Operations dashboard");
  });

  it("loads explicit links without waiting for the menu or applying the saved homepage", async () => {
    window.history.replaceState(null, "", "/ui#/pages/receipts");
    await start();
    expect(configRequest).toHaveBeenCalledWith(
      "receipts",
      new URLSearchParams(),
    );
    await act(async () => pendingMenu.resolve(menu));
    expect(window.location.hash).toBe("#/pages/receipts");
    expect(dashboardMounts).not.toHaveBeenCalled();
  });

  it("allows unauthenticated users to sign in without waiting for the menu", async () => {
    whoAmI.mockResolvedValue({ authenticated: false });
    await start();
    expect(container.textContent).toContain("Sign in");
    expect(menuRequest).not.toHaveBeenCalled();
  });
});
