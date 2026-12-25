import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { confirmDialog, http } = vi.hoisted(() => ({
  confirmDialog: vi.fn(async (_message: string) => false),
  http: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    patch: vi.fn(),
  },
}));

vi.mock("../../../gui/src/lib/http", () => ({ http }));
vi.mock("../../../gui/src/lib/dialogs", async (original) => ({
  ...(await original<typeof import("../../../gui/src/lib/dialogs")>()),
  confirmDialog,
}));

import WaveOrderSelection from "../../../gui/src/modules/WaveOrderSelection";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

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

describe("WaveOrderSelection loading", () => {
  it("can retry a failed wave request and clears the stale error", async () => {
    http.get
      .mockRejectedValueOnce(new Error("Wave temporarily unavailable"))
      .mockResolvedValueOnce({
        success: true,
        wave: {
          id: 92,
          name: "E2E-WAVE-145501",
          status: "COMPLETE",
          priority: 0,
          auto_allocate: false,
          wave_profile_id: null,
        },
        orders: [],
      });
    http.post.mockResolvedValue({ success: true, orders: [] });

    act(() => {
      root?.render(
        <WaveOrderSelection
          pageName="wave_order_selection"
          urlParams={new URLSearchParams("wave_id=92&view=none")}
          pageConfig={{
            page: {
              name: "wave_order_selection",
              alias: "Wave Order Selection",
              type: "wave_order_selection",
            },
            config: { wave_config: { auto_refresh_enabled: false } },
          }}
        />,
      );
    });
    await flushEffects();

    expect(container?.textContent).toContain("Wave temporarily unavailable");
    const retry = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.trim() === "Try again",
    );
    expect(retry).toBeTruthy();

    await act(async () => {
      retry?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await flushEffects();

    expect(container?.textContent).toContain("E2E-WAVE-145501");
    expect(container?.textContent).not.toContain(
      "Wave temporarily unavailable",
    );
    expect(http.get).toHaveBeenNthCalledWith(
      2,
      "/api/waves/92",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("renders a bounded page, searches all orders and loads candidates only in add mode", async () => {
    const orders = Array.from({ length: 1000 }, (_, i) => ({
      id: `ORDER-${String(i).padStart(4, "0")}`, customer: "Customer", order_type: "TEST",
      line_count: 3, total_units: 10, fully_allocated: false,
      lines_allocated_pct: 0, units_allocated_pct: 0, picked_pct: 0,
    }));
    http.get.mockResolvedValue({ success: true, wave: {
      id: 98, name: "Volume wave", status: "CREATED", priority: 0,
      auto_allocate: false, wave_profile_id: null,
    }, orders });
    http.post.mockResolvedValue({ success: true, orders: [] });
    act(() => root?.render(<WaveOrderSelection pageName="wave_order_selection" urlParams={new URLSearchParams("wave_id=98")} />));
    await flushEffects();
    expect(container?.querySelectorAll("tbody tr")).toHaveLength(50);
    expect(http.post).not.toHaveBeenCalled();
    const button = (label: string) => Array.from(container!.querySelectorAll("button")).find(b => b.textContent?.trim() === label)!;
    await act(async () => button("Next").click());
    expect(container?.textContent).toContain("ORDER-0050");
    expect(container?.textContent).toContain("Page 2 of 20");
    const search = container!.querySelector<HTMLInputElement>('input[placeholder="Search orders..."]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(search, "ORDER-0999");
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(container?.querySelectorAll("tbody tr")).toHaveLength(1);
    expect(container?.textContent).toContain("ORDER-0999");
    await act(async () => button("Add Orders").click());
    await flushEffects();
    expect(http.post).toHaveBeenCalledWith("/wave_management/api/orders/available", { profile_id: null, wave_id: 98 }, expect.anything());
  });

  it("does not overlap automatic refreshes while a wave request is pending", async () => {
    vi.useFakeTimers();
    try {
      http.get.mockImplementation(() => new Promise(() => {}));
      act(() => root?.render(<WaveOrderSelection pageName="wave_order_selection" urlParams={new URLSearchParams("wave_id=98")} pageConfig={{ page: { name: "wave_order_selection", alias: "Wave", type: "wave_order_selection" }, config: { wave_config: { auto_refresh_enabled: true, auto_refresh_interval: 5 } } }} />));
      await act(async () => { vi.advanceTimersByTime(20000); });
      expect(http.get).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("follows an automatic wave until it is released, then stops", async () => {
    vi.useFakeTimers();
    try {
      const wave = {
        id: 5, name: "Auto wave", status: "ALLOCATING", priority: 0, wave_profile_id: null,
        auto_allocate: true, auto_cluster: true, auto_release: true,
      };
      const answers = [wave, { ...wave, status: "CLUSTERING" }, { ...wave, status: "RELEASED", released_at: "2026-12-24T10:00:00Z" }];
      http.get.mockImplementation(async () => ({ success: true, wave: answers.length > 1 ? answers.shift() : answers[0], orders: [] }));
      act(() => root?.render(<WaveOrderSelection pageName="wave_order_selection" urlParams={new URLSearchParams("wave_id=5")} />));
      await flushEffects();
      expect(container?.textContent).toContain("Automatic when allocated");
      expect(container?.textContent).toContain("Automatic when ready");
      for (let seconds = 0; seconds < 10; seconds += 2) {
        await act(async () => { vi.advanceTimersByTime(2000); });
        await flushEffects();
      }
      expect(container?.textContent).toContain("RELEASED");
      expect(http.get).toHaveBeenCalledTimes(3);
      expect(http.patch).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([
    [true, true, "Are you sure you want to queue allocation? It is then clustered and released automatically."],
    [true, false, "Are you sure you want to queue allocation? It is then clustered automatically."],
    // Release can't follow by itself while clustering waits for a person.
    [false, true, "Are you sure you want to queue allocation?"],
  ])("says what one click sets off (cluster %s, release %s)", async (auto_cluster, auto_release, message) => {
    http.get.mockResolvedValue({
      success: true,
      wave: { id: 6, name: "Wave", status: "CREATED", priority: 0, wave_profile_id: null, auto_allocate: false, auto_cluster, auto_release },
      orders: [{ order_id: "SO-1", line_count: 1 }],
    });
    act(() => root?.render(<WaveOrderSelection pageName="wave_order_selection" urlParams={new URLSearchParams("wave_id=6")} />));
    await flushEffects();
    const button = [...container!.querySelectorAll("button")].find((b) => b.textContent?.includes("Queue Allocation"));
    await act(async () => { button!.click(); });
    expect(confirmDialog).toHaveBeenLastCalledWith(message);
    expect(http.post).not.toHaveBeenCalled();
  });
});
