import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DelayedLoading } from "../../../gui/src/components/core/DelayedLoading";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
const render = async (active: boolean) => {
  await act(async () => {
    root.render(
      <DelayedLoading active={active} fallback="Ready">
        Loading…
      </DelayedLoading>,
    );
  });
};
const advance = async (ms: number) => {
  await act(async () => {
    vi.advanceTimersByTime(ms);
  });
};

beforeEach(() => {
  vi.useFakeTimers();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => {
    root.unmount();
  });
  container.remove();
  vi.useRealTimers();
});

describe("delayed loading feedback", () => {
  it("never shows feedback for a request that finishes within one second", async () => {
    await render(true);
    await advance(999);
    expect(container.textContent).toBe("Ready");
    await render(false);
    await advance(2000);
    expect(container.textContent).toBe("Ready");
  });

  it("shows slow-request feedback at one second and removes it as soon as loading finishes", async () => {
    await render(true);
    await advance(999);
    expect(container.textContent).toBe("Ready");
    await advance(1);
    expect(container.textContent).toBe("Loading…");
    await render(false);
    expect(container.textContent).toBe("Ready");
  });

  it("starts a fresh delay for every loading cycle", async () => {
    await render(true);
    await advance(1000);
    await render(false);
    await render(true);
    expect(container.textContent).toBe("Ready");
    await advance(999);
    expect(container.textContent).toBe("Ready");
    await advance(1);
    expect(container.textContent).toBe("Loading…");
  });

  it("cancels the pending timer when its page or modal unmounts", async () => {
    await render(true);
    await act(async () => {
      root.render(null);
    });
    expect(vi.getTimerCount()).toBe(0);
    await advance(2000);
    expect(container.textContent).toBe("");
  });
});
