import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PageTransition } from "../../../gui/src/components/core/PageTransition";
import { DelayedLoading } from "../../../gui/src/components/core/DelayedLoading";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let container: HTMLDivElement;
let root: Root;
const render = async (name: string, loading: boolean, error = false) => {
  await act(async () => {
    root.render(
      <PageTransition pageKey={name}>
        <DelayedLoading active={loading}>Loading rows…</DelayedLoading>
        <div data-content={name}>
          {error ? "Request failed" : `${name} rows`}
        </div>
      </PageTransition>,
    );
  });
};
const frames = async () => {
  await act(async () => {
    vi.advanceTimersByTime(32);
  });
};
const slot = (name: string) =>
  container.querySelector<HTMLElement>(`[data-page-transition="${name}"]`);

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
    window.setTimeout(() => callback(Date.now()), 16),
  );
  vi.stubGlobal("cancelAnimationFrame", (id: number) =>
    window.clearTimeout(id),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => {
    root.unmount();
  });
  container.remove();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("page transitions", () => {
  it("acknowledges navigation at 150 ms without delaying the destination or flashing large loading text", async () => {
    await render("orders", false);
    await frames();
    await render("problem_orders", true);
    await act(async () => { vi.advanceTimersByTime(149); });
    expect(container.querySelector('[role="progressbar"]')).toBeNull();
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(container.querySelector('[role="progressbar"]')).not.toBeNull();
    expect(container.querySelector('[role="status"]')).toBeNull();
    await render("problem_orders", false);
    await frames();
    expect(slot("orders")).toBeNull();
    expect(slot("problem_orders")!.style.visibility).toBe("");
    expect(container.querySelector('[role="progressbar"]')).toBeNull();
  });

  it("keeps the old page visible until new data is ready, then reveals the same destination instance", async () => {
    await render("orders", false);
    await frames();
    const orders = slot("orders");
    await render("receipts", true);
    await frames();
    expect(slot("orders")).toBe(orders);
    expect(orders!.style.visibility).toBe("");
    expect(orders!.hasAttribute("inert")).toBe(true);
    expect(slot("receipts")!.style.visibility).toBe("hidden");
    const receipts = container.querySelector('[data-content="receipts"]');
    await render("receipts", false);
    await frames();
    expect(slot("orders")).toBeNull();
    expect(slot("receipts")!.style.visibility).toBe("");
    expect(slot("receipts")!.hasAttribute("inert")).toBe(false);
    expect(container.querySelector('[data-content="receipts"]')).toBe(receipts);
  });

  it("drops superseded destinations and can cancel back to the current page", async () => {
    await render("orders", false);
    await frames();
    await render("receipts", true);
    await render("items", true);
    await frames();
    expect(slot("receipts")).toBeNull();
    expect(slot("orders")).not.toBeNull();
    expect(slot("items")!.style.visibility).toBe("hidden");
    await render("orders", false);
    await frames();
    expect(slot("items")).toBeNull();
    expect(slot("orders")!.hasAttribute("inert")).toBe(false);
  });

  it("shows delayed progress for slow navigation and reveals errors without waiting forever", async () => {
    await render("orders", false);
    await frames();
    await render("receipts", true);
    await act(async () => {
      vi.advanceTimersByTime(999);
    });
    expect(container.querySelector('[role="status"]')).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    expect(container.querySelector('[role="status"]')!.textContent).toBe(
      "Loading page…",
    );
    await render("receipts", false, true);
    await frames();
    expect(slot("orders")).toBeNull();
    expect(slot("receipts")!.textContent).toBe("Request failed");
    expect(container.querySelector('[role="status"]')).toBeNull();
  });
});

it('allows a page to appear while an optional dropdown lookup is still loading', async () => {
  await render('orders', false)
  await frames()
  await act(async () => {
    root.render(<PageTransition pageKey="form">
      <div data-content="form">Form fields</div>
      <DelayedLoading active blocksPage={false}>Loading choices…</DelayedLoading>
    </PageTransition>)
  })
  await frames()
  expect(slot('orders')).toBeNull()
  expect(slot('form')!.style.visibility).toBe('')
  expect(slot('form')!.textContent).toBe('Form fields')
})
