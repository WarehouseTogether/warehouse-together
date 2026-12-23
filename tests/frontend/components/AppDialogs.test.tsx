import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { AppDialogs } from "../../../gui/src/components/core/AppDialogs";
import { Modal } from "../../../gui/src/components/core/Modal";
import {
  alertDialog,
  choiceDialog,
  confirmDialog,
  promptDialog,
} from "../../../gui/src/lib/dialogs";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
const button = (label: string) =>
  Array.from(document.querySelectorAll("button")).find(
    (el) => el.textContent === label,
  )!;
const click = async (label: string) => {
  await act(async () => button(label).click());
};

beforeEach(async () => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<AppDialogs />));
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe("app dialogs", () => {
  it("cannot be closed until its tick box is ticked", async () => {
    let closed = false;
    await act(async () => {
      void alertDialog("Key: abc", {
        confirmLabel: "Done",
        acknowledge: "I have stored this key",
      }).then(() => {
        closed = true;
      });
    });
    await act(async () => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    });
    await click("Done");
    expect(closed).toBe(false);
    await act(async () =>
      document
        .querySelector<HTMLInputElement>('[role="dialog"] input[type=checkbox]')!
        .click(),
    );
    await click("Done");
    expect(closed).toBe(true);
  });

  it("waits for explicit confirmation and rejects duplicate requests", async () => {
    let result!: Promise<boolean>;
    await act(async () => {
      result = confirmDialog("Create this order?");
    });
    let settled = false;
    void result.then(() => {
      settled = true;
    });
    expect(settled).toBe(false);
    expect(await confirmDialog("Create this order?")).toBe(false);
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1);
    await click("Confirm");
    expect(await result).toBe(true);
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  });

  it.each(["Cancel", "Escape", "Close", "Backdrop"])(
    "cancels without accepting via %s",
    async (method) => {
      let result!: Promise<boolean>;
      await act(async () => {
        result = confirmDialog("Ship this order?");
      });
      await act(async () => {
        if (method === "Escape")
          document.dispatchEvent(
            new KeyboardEvent("keydown", { key: "Escape" }),
          );
        else if (method === "Close")
          document
            .querySelector<HTMLButtonElement>('[aria-label="Close modal"]')!
            .click();
        else if (method === "Backdrop")
          document
            .querySelector<HTMLElement>("[data-dialog-backdrop]")!
            .click();
        else button("Cancel").click();
      });
      expect(await result).toBe(false);
    },
  );

  it("distinguishes an explicit secondary choice from dismissal", async () => {
    const options = {
      confirmLabel: "Remove and deallocate",
      cancelLabel: "Remove only",
    };
    let result!: Promise<boolean | null>;
    await act(async () => {
      result = choiceDialog("Release stock?", options);
    });
    await click("Remove only");
    expect(await result).toBe(false);
    await act(async () => {
      result = choiceDialog("Release stock?", options);
    });
    await act(async () =>
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })),
    );
    expect(await result).toBeNull();
  });

  it("preserves prompt defaults, submits edited text, and returns null on cancellation", async () => {
    let result!: Promise<string | null>;
    await act(async () => {
      result = promptDialog("Version name", "Version 1");
    });
    const input = document.querySelector("input")!;
    expect(input.value).toBe("Version 1");
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "Version 2");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () =>
      input.form!.dispatchEvent(
        new Event("submit", { bubbles: true, cancelable: true }),
      ),
    );
    expect(await result).toBe("Version 2");
    await act(async () => {
      result = promptDialog("Version name", "Version 1");
    });
    await click("Cancel");
    expect(await result).toBeNull();
  });

  it("shows messages as text and closes with OK", async () => {
    let result!: Promise<void>;
    await act(async () => {
      result = alertDialog("<script>example</script>\nSecond line");
    });
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain(
      "<script>example</script>",
    );
    expect(document.querySelector("script")).toBeNull();
    await click("OK");
    await result;
  });

  it("retains background errors while a confirmation is open", async () => {
    let confirmation!: Promise<boolean>;
    let notice!: Promise<void>;
    await act(async () => {
      confirmation = confirmDialog("Continue?");
      notice = alertDialog("Background request failed");
    });
    await click("Cancel");
    expect(await confirmation).toBe(false);
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain(
      "Background request failed",
    );
    await click("OK");
    await notice;
  });

  it("layers above an existing modal and restores its focus", async () => {
    await act(async () =>
      root.render(
        <>
          <Modal isOpen title="Parent" onClose={() => {}}>
            <button>Opener</button>
          </Modal>
          <AppDialogs />
        </>,
      ),
    );
    button("Opener").focus();
    let result!: Promise<boolean>;
    await act(async () => {
      result = confirmDialog("Continue?");
    });
    const parent = document.querySelector<HTMLElement>(
      '[aria-label="Parent"]',
    )!;
    expect(parent.hasAttribute("inert")).toBe(true);
    await click("Cancel");
    expect(await result).toBe(false);
    expect(parent.hasAttribute("inert")).toBe(false);
    expect(document.activeElement).toBe(button("Opener"));
  });

  it.each(["hashchange", "popstate", "unmount"])(
    "cancels pending work on %s",
    async (event) => {
      let result!: Promise<boolean>;
      await act(async () => {
        result = confirmDialog("Continue?");
      });
      await act(async () => {
        if (event === "unmount") root.render(null);
        else window.dispatchEvent(new Event(event));
      });
      expect(await result).toBe(false);
    },
  );
});
