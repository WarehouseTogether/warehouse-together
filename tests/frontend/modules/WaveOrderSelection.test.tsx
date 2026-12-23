import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { http } = vi.hoisted(() => ({
  http: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    patch: vi.fn(),
  },
}));

vi.mock("../../../gui/src/lib/http", () => ({ http }));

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
});
