import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { PageOverlayRenderer } from "../../../gui/src/providers/PageOverlayRenderer";

vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({ refreshOverlayContent: vi.fn() }),
}));
vi.mock("../../../gui/src/modules/EmbeddedPage", () => ({
  default: () => null,
}));
vi.mock("../../../gui/src/modules/PageEditorPopover", () => ({
  default: () => null,
}));
(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

it("delays modal loading feedback and hides it immediately when closing", async () => {
  vi.useFakeTimers();
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const overlay = {
    id: "test",
    mode: "modal" as const,
    title: "Test modal",
    page: "test",
    params: new URLSearchParams(),
  };
  const render = async (isClosing = false) => {
    await act(async () => {
      root.render(
        <PageOverlayRenderer
          overlay={overlay}
          onClose={() => {}}
          contentReady={false}
          setContentReady={() => {}}
          isClosing={isClosing}
        />,
      );
    });
  };
  try {
    await render();
    await act(async () => {
      vi.advanceTimersByTime(999);
    });
    expect(document.body.textContent).not.toContain("Loading…");
    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    expect(document.body.textContent).toContain("Loading…");
    await render(true);
    expect(document.body.textContent).not.toContain("Loading…");
  } finally {
    await act(async () => {
      root.unmount();
    });
    container.remove();
    vi.useRealTimers();
  }
});
