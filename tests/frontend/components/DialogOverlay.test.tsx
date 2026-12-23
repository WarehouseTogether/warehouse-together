import React, { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DialogOverlay,
  DialogPanel,
} from "../../../gui/src/components/core/DialogOverlay";
import { Modal } from "../../../gui/src/components/core/Modal";
import ActionMenu from "../../../gui/src/modules/editor/components/ActionMenu";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
const parentClosed = vi.fn();
const childClosed = vi.fn();

function Example({ dismissible = true }: { dismissible?: boolean }) {
  const [parent, setParent] = useState(false);
  const [child, setChild] = useState(false);
  return (
    <>
      <button onClick={() => setParent(true)}>Open parent</button>
      <button>Outside</button>
      <Modal
        isOpen={parent}
        title="Parent"
        dismissible={dismissible}
        onClose={() => {
          parentClosed();
          setParent(false);
        }}
      >
        <input aria-label="Draft" defaultValue="keep this draft" />
        <button onClick={() => setChild(true)}>Open child</button>
        <ActionMenu
          groups={[{ items: [{ label: "Menu action", onClick: () => {} }] }]}
        />
        {child && (
          <DialogOverlay
            label="Child"
            onClose={() => {
              childClosed();
              setChild(false);
            }}
          >
            <DialogPanel>
              <input aria-label="Child field" />
              <button>Last child button</button>
            </DialogPanel>
          </DialogOverlay>
        )}
      </Modal>
      {/* A closed sibling must not undo another modal's scroll lock. */}
      <Modal isOpen={false} title="Closed" onClose={() => {}}>
        Closed content
      </Modal>
    </>
  );
}

const dialog = (label: string) =>
  document.querySelector<HTMLElement>(
    `[role="dialog"][aria-label="${label}"]`,
  )!;
const button = (label: string) =>
  Array.from(document.querySelectorAll("button")).find(
    (el) => el.textContent === label,
  )!;
async function click(element: HTMLElement) {
  await act(async () => {
    element.focus();
    element.click();
  });
}
async function key(value: string, shiftKey = false) {
  await act(async () => {
    document.activeElement!.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: value,
        shiftKey,
        bubbles: true,
        cancelable: true,
      }),
    );
  });
}

beforeEach(() => {
  parentClosed.mockClear();
  childClosed.mockClear();
  document.body.style.overflow = "auto";
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  document.body.style.overflow = "";
});

describe("shared dialog behaviour", () => {
  it("portals above the app, locks scrolling until the last dialog closes, and restores focus", async () => {
    await act(async () =>
      root.render(
        <React.StrictMode>
          <Example />
        </React.StrictMode>,
      ),
    );
    const opener = button("Open parent");
    await click(opener);
    expect(dialog("Parent").parentElement).toBe(document.body);
    expect(container.hasAttribute("inert")).toBe(true);
    expect(document.body.style.overflow).toBe("hidden");
    const draft = dialog("Parent").querySelector<HTMLInputElement>("input")!;
    draft.value = "unsaved changes";
    const childOpener = button("Open child");
    await click(childOpener);
    expect(dialog("Parent").hasAttribute("inert")).toBe(true);
    expect(dialog("Child").hasAttribute("inert")).toBe(false);
    expect(Number(dialog("Child").style.zIndex)).toBeGreaterThan(
      Number(dialog("Parent").style.zIndex),
    );
    await key("Escape");
    expect(childClosed).toHaveBeenCalledTimes(1);
    expect(parentClosed).not.toHaveBeenCalled();
    expect(dialog("Child")).toBeNull();
    expect(document.activeElement).toBe(childOpener);
    expect(document.body.style.overflow).toBe("hidden");
    expect(draft.value).toBe("unsaved changes");
    expect(dialog("Parent").hasAttribute("inert")).toBe(false);
    await key("Escape");
    expect(dialog("Parent")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect(document.body.style.overflow).toBe("auto");
    expect(container.hasAttribute("inert")).toBe(false);
  });

  it("traps Tab, Shift+Tab and programmatic focus within the top dialog", async () => {
    await act(async () => root.render(<Example />));
    await click(button("Open parent"));
    await click(button("Open child"));
    const first = dialog("Child").querySelector("input")!;
    const last = button("Last child button");
    first.focus();
    await key("Tab", true);
    expect(document.activeElement).toBe(last);
    await key("Tab");
    expect(document.activeElement).toBe(first);
    button("Outside").focus();
    expect(dialog("Child").contains(document.activeElement)).toBe(true);
  });

  it("dismisses only the top backdrop and preserves the parent contents", async () => {
    await act(async () => root.render(<Example />));
    await click(button("Open parent"));
    await click(button("Open child"));
    await click(
      dialog("Parent").querySelector<HTMLElement>("[data-dialog-backdrop]")!,
    );
    expect(parentClosed).not.toHaveBeenCalled();
    await click(
      dialog("Child").querySelector<HTMLElement>("[data-dialog-backdrop]")!,
    );
    expect(childClosed).toHaveBeenCalledTimes(1);
    expect(dialog("Parent")).not.toBeNull();
    await click(
      dialog("Parent").querySelector<HTMLElement>("[data-dialog-backdrop]")!,
    );
    expect(parentClosed).toHaveBeenCalledTimes(1);
  });

  it("keeps required dialogs open on Escape and backdrop clicks", async () => {
    await act(async () => root.render(<Example dismissible={false} />));
    await click(button("Open parent"));
    await key("Escape");
    await click(
      dialog("Parent").querySelector<HTMLElement>("[data-dialog-backdrop]")!,
    );
    expect(parentClosed).not.toHaveBeenCalled();
    expect(document.body.style.overflow).toBe("hidden");
  });

  it("keeps portalled action menus inside the dialog focus boundary", async () => {
    await act(async () => root.render(<Example />));
    await click(button("Open parent"));
    await click(
      dialog("Parent").querySelector<HTMLButtonElement>(
        '[aria-label="Actions"]',
      )!,
    );
    const menu = document.querySelector<HTMLElement>('[role="menu"]')!;
    expect(dialog("Parent").contains(menu)).toBe(true);
    button("Menu action").focus();
    expect(document.activeElement).toBe(button("Menu action"));
    await key("Escape");
    expect(document.querySelector('[role="menu"]')).toBeNull();
    expect(parentClosed).not.toHaveBeenCalled();
  });

  it("keeps focus and scroll locked throughout delayed loading and closing", async () => {
    const close = vi.fn();
    const render = (ready: boolean, closing: boolean) =>
      act(async () =>
        root.render(
          <DialogOverlay
            label="Loading page"
            onClose={close}
            ready={ready}
            closing={closing}
            backdropVisible={ready && !closing}
          >
            <DialogPanel animated={false}>
              <button>Page action</button>
            </DialogPanel>
          </DialogOverlay>,
        ),
      );
    await render(false, false);
    const original = dialog("Loading page");
    expect(original.getAttribute("aria-busy")).toBe("true");
    await render(true, false);
    expect(dialog("Loading page")).toBe(original);
    await render(true, true);
    await key("Escape");
    expect(close).not.toHaveBeenCalled();
    expect(document.body.style.overflow).toBe("hidden");
    await act(async () => root.render(null));
    expect(document.body.style.overflow).toBe("auto");
  });
});
