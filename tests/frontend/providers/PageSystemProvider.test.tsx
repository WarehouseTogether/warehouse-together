import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePageSystem } from "../../../gui/src/providers/PageSystemContext";
import { PageSystemProvider } from "../../../gui/src/providers/PageSystemProvider";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

function FlashTrigger() {
  const { showFlash } = usePageSystem();
  return (
    <>
      <button onClick={() => showFlash("Action completed")}>
        Complete action
      </button>
      <button onClick={() => showFlash("Action failed", "error")}>
        Fail action
      </button>
    </>
  );
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  vi.useFakeTimers();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  root = null;
  container = null;
  vi.useRealTimers();
});

describe("PageSystemProvider flash messages", () => {
  it("overlays a success pill and removes it after fading", async () => {
    act(() => {
      root?.render(
        <PageSystemProvider>
          <FlashTrigger />
        </PageSystemProvider>,
      );
    });

    const trigger = container?.querySelector("button") as HTMLButtonElement;
    await act(async () => trigger.click());

    const flash = container?.querySelector('[role="status"]') as HTMLElement;
    expect(flash.textContent).toContain("Action completed");
    expect(flash.className).toContain("fixed");
    expect(flash.className).toContain("rounded-full");
    expect(flash.className).toContain("opacity-100");

    act(() => vi.advanceTimersByTime(2600));
    expect(flash.className).toContain("opacity-0");

    act(() => vi.advanceTimersByTime(400));
    expect(container?.querySelector('[role="status"]')).toBeNull();
  });

  it("keeps an error on screen long enough to read", async () => {
    act(() => {
      root?.render(
        <PageSystemProvider>
          <FlashTrigger />
        </PageSystemProvider>,
      );
    });

    const trigger = Array.from(
      container?.querySelectorAll("button") || [],
    ).find(
      (button) => button.textContent === "Fail action",
    ) as HTMLButtonElement;
    await act(async () => trigger.click());

    const flash = container?.querySelector('[role="alert"]') as HTMLElement;
    expect(flash.textContent).toContain("Action failed");
    expect(flash.className).toContain("fixed");
    expect(flash.className).toContain("bg-red-600");
    expect(flash.className).toContain("opacity-100");

    act(() => vi.advanceTimersByTime(5000));
    expect(container?.querySelector('[role="alert"]')).not.toBeNull();
    act(() => vi.advanceTimersByTime(3000));
    expect(container?.querySelector('[role="alert"]')).toBeNull();
  });

  it("clears an error, but not a success, when the page changes", async () => {
    window.location.hash = "#/pages/first?day=1";
    act(() => {
      root?.render(<PageSystemProvider><FlashTrigger /></PageSystemProvider>);
    });
    const press = (label: string) => act(async () => {
      Array.from(container!.querySelectorAll("button")).find((b) => b.textContent === label)!.click();
    });
    const go = (hash: string) => act(() => {
      window.location.hash = hash;
      window.dispatchEvent(new Event("hashchange"));
    });
    await press("Fail action");
    go("#/pages/first?day=2");
    expect(container?.querySelector('[role="alert"]')).not.toBeNull();
    go("#/pages/second");
    expect(container?.querySelector('[role="alert"]')).toBeNull();
    await press("Complete action");
    go("#/pages/third");
    expect(container?.querySelector('[role="status"]')).not.toBeNull();
  });
});
