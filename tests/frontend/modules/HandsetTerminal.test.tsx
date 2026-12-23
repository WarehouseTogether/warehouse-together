import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { HandsetState } from "../../../gui/src/hooks/useHandsetSocket";

const mocks = vi.hoisted(() => ({
  sendInput: vi.fn(),
  reconnect: vi.fn(),
  clearMessages: vi.fn(),
  emitStartInstall: vi.fn(),
}));
let state: HandsetState;
vi.mock("../../../gui/src/hooks/useHandsetSocket", () => ({
  useHandsetSocket: () => ({ state, ...mocks }),
}));
vi.mock("../../../gui/src/lib/api", () => ({
  getHandsetConfig: vi.fn().mockResolvedValue({ handset_server_port: 8081 }),
}));
import HandsetTerminal from "../../../gui/src/modules/HandsetTerminal";
import { getHandsetConfig } from "../../../gui/src/lib/api";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getHandsetConfig).mockResolvedValue({ handset_server_port: 8081 });
  state = {
    connected: true,
    connecting: false,
    title: "Receive stock",
    currentRequest: {
      title: "Scan the item barcode",
      type: "input",
      options: ["Back", "1. Help"],
    },
    messages: [],
  };
  window.history.replaceState(null, "", "/handset");
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});
const render = async () => {
  await act(async () => root.render(<HandsetTerminal />));
};
const button = (label: string) => {
  const result = [...container.querySelectorAll("button")].find(
    (b) => b.textContent === label || b.getAttribute("aria-label") === label,
  );
  expect(result, label).toBeTruthy();
  return result!;
};
const click = async (label: string) => {
  await act(async () => button(label).click());
};
const type = async (value: string) => {
  const input = container.querySelector("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return input;
};
const key = async (target: Element, value: string) => {
  await act(async () =>
    target.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: value,
        bubbles: true,
        cancelable: true,
      }),
    ),
  );
};

it("uses the standard layout by default and switches without losing the prompt or draft", async () => {
  window.history.replaceState(null, "", "/handset?warehouse=1#handset");
  await render();
  expect(container.querySelector('[aria-label="Handset terminal"]')).not.toBeNull();
  await type("SKU-42");
  await click("Open handset menu");
  await click("Use classic layout");
  expect(container.querySelector('[aria-label="Handset terminal"]')).toBeNull();
  expect(container.querySelector("input")!.value).toBe("SKU-42");
  expect(window.location.search).toBe("?warehouse=1&layout=classic");
  expect(window.location.hash).toBe("#handset");
  await click("Open handset menu");
  await click("Use standard layout");
  expect(container.querySelector('[aria-label="Handset terminal"]')).not.toBeNull();
  expect(container.querySelector("input")!.value).toBe("SKU-42");
  expect(window.location.search).toBe("?warehouse=1");
  expect(mocks.sendInput).not.toHaveBeenCalled();
  expect(mocks.reconnect).not.toHaveBeenCalled();
});

it.each(["/handset?experimental=true", "/#handset"])("uses the standard layout at %s", async url => {
  window.history.replaceState(null, "", url);
  await render();
  expect(container.querySelector('[aria-label="Handset terminal"]')).not.toBeNull();
});

it.each(["/handset?layout=classic", "/handset?experimental=false"])("supports a bookmarked classic layout at %s", async url => {
  window.history.replaceState(null, "", url);
  await render();
  expect(container.querySelector('[aria-label="Handset terminal"]')).toBeNull();
  await click("Open handset menu");
  await click("Use standard layout");
  expect(container.querySelector('[aria-label="Handset terminal"]')).not.toBeNull();
  expect(window.location.search).toBe("");
});

it("sends the exact scanned value once on Enter and does not turn digits into option selections", async () => {
  await render();
  const input = await type("123456789");
  await key(input, "1");
  expect(mocks.sendInput).not.toHaveBeenCalled();
  await key(input, "Enter");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith(
    "123456789",
    undefined,
  );
});

it("preserves numeric input metadata and submits through the footer form button", async () => {
  state.currentRequest = {
    title: "Enter quantity",
    type: "input",
    options: ["Back"],
    input_type: "number",
    input_mode: "decimal",
    input_suffix: "Cases",
  };
  await render();
  const input = await type("2.5");
  expect(input.type).toBe("number");
  expect(input.inputMode).toBe("decimal");
  expect(input.step).toBe("any");
  expect(container.textContent).toContain("Cases");
  await click("Continue");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith("2.5", undefined);
  await click("Back");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("back", undefined, true);
});

it("sends original numbered options for both taps and hardware shortcuts", async () => {
  state.currentRequest = {
    title: "Select item",
    type: "buttons",
    options: ["1. Inbound", "2. Replenish", "Back"],
  };
  await render();
  await click("1Inbound");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("1. Inbound", undefined, true);
  await key(document.body, "2");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("2. Replenish", undefined, true);
  await key(document.body, "Backspace");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("back", undefined, true);
});

it("does not submit a prompt while interacting with the menu or a focused button", async () => {
  await render();
  await key(button("Back"), "Enter");
  expect(mocks.sendInput).not.toHaveBeenCalled();
  await click("Open handset menu");
  await key(document.body, "Enter");
  expect(mocks.sendInput).not.toHaveBeenCalled();
});

it("hides workflow controls while disconnected and exposes reconnect", async () => {
  state.connected = false;
  await render();
  expect(container.querySelector("input")).toBeNull();
  expect(container.textContent).toContain("Connection lost");
  await key(document.body, "Enter");
  expect(mocks.sendInput).not.toHaveBeenCalled();
  await click("Reconnect");
  expect(mocks.reconnect).toHaveBeenCalledTimes(1);
});

it("supports alert acknowledgement and keeps technical errors available in a disclosure", async () => {
  state.currentRequest = {
    title: "Could not find that item",
    type: "alert",
    details: "Diagnostic information",
  };
  await render();
  expect(container.textContent).toContain("Could not find that item");
  expect(container.querySelector("details")!.open).toBe(false);
  expect(container.querySelector("pre")!.textContent).toBe(
    "Diagnostic information",
  );
  await click("Continue");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith("", undefined, true);
});

it("fits the visible viewport when the mobile keyboard opens and ignores pinch zoom", async () => {
  const viewport = Object.assign(new EventTarget(), { height: 844, scale: 1 });
  vi.stubGlobal("visualViewport", viewport);
  try {
    await render();
    const shell = container.querySelector<HTMLElement>(
      '[aria-label="Handset terminal"]',
    )!;
    expect(shell.style.getPropertyValue("--handset-visible-height")).toBe(
      "844px",
    );
    viewport.height = 420;
    await act(async () => {
      viewport.dispatchEvent(new Event("resize"));
    });
    expect(shell.style.getPropertyValue("--handset-visible-height")).toBe(
      "420px",
    );
    viewport.scale = 2;
    viewport.height = 210;
    await act(async () => {
      viewport.dispatchEvent(new Event("resize"));
    });
    expect(shell.style.getPropertyValue("--handset-visible-height")).toBe(
      "420px",
    );
  } finally {
    vi.unstubAllGlobals();
  }
});

it("shows the current menu folder once instead of generic menu instructions", async () => {
  state.currentRequest = {
    title: "Select item (in: 1. Inbound/1. Receive/)",
    type: "buttons",
    options: ["1. PO Receive", "Back"],
  };
  await render();
  expect(container.querySelector("h1")!.textContent).toBe("Receive");
  expect(container.textContent).not.toContain("Select item");
  expect(container.textContent).not.toContain("Choose an option");
  expect(container.textContent).not.toContain("Handset workspace");
  await click("1PO Receive");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith(
    "1. PO Receive",
    undefined,
    true,
  );
});

it("preserves process-specific instructions and uses the prompt as the input label when the helper is hidden", async () => {
  state.currentRequest!.input_label = "";
  await render();
  const input = container.querySelector("input")!;
  expect(
    document.getElementById(input.getAttribute("aria-labelledby")!)!
      .textContent,
  ).toBe("Scan the item barcode");
  expect(container.querySelector("h1")!.textContent).toBe("Receive stock");
  state.currentRequest = {
    title: "Select item for inspection: check the batch first",
    type: "buttons",
    options: ["Item A"],
  };
  await render();
  expect(container.textContent).toContain(
    "Select item for inspection: check the batch first",
  );
});

it("omits unspecified labels and uses the main prompt as the accessible input name", async () => {
  await render();
  const input = container.querySelector("input")!;
  expect(container.querySelector("label")).toBeNull();
  expect(container.textContent).not.toContain("Instructions");
  expect(container.textContent).not.toContain("Scan or type your response");
  expect(
    document.getElementById(input.getAttribute("aria-labelledby")!)!
      .textContent,
  ).toBe("Scan the item barcode");
  expect(input.getAttribute("aria-describedby")).toBeNull();
});

it("supports step-specific input labels without leaking them into the next step", async () => {
  state.currentRequest = {
    title: "Expected: 12 cases",
    type: "input",
    input_label: "Enter the quantity received",
    input_type: "number",
    input_suffix: "Cases",
  };
  await render();
  const input = container.querySelector("input")!;
  expect(container.querySelector("label")!.textContent).toBe(
    "Enter the quantity received",
  );
  const descriptions = input
    .getAttribute("aria-describedby")!
    .split(" ")
    .map((id) => document.getElementById(id)!.textContent);
  expect(descriptions).toEqual(["Expected: 12 cases", "Cases"]);
  await type("12");
  await click("Continue");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith("12", undefined);
  state.currentRequest = {
    title: "Destination",
    type: "input",
    inputLabel: "Scan the destination location",
  };
  await render();
  expect(container.querySelector("label")!.textContent).toBe(
    "Scan the destination location",
  );
  state.currentRequest = { title: "Next item", type: "input" };
  await render();
  expect(container.querySelector("label")).toBeNull();
});

it("styles the alert message type as an error without inspecting its text", async () => {
  state.currentRequest = {
    title: "Purchase Order Not Found",
    type: "alert",
  };
  await render();
  const alert = container.querySelector('[role="alert"]')!;
  expect(alert).not.toBeNull();
  expect(alert.textContent).toContain("Purchase Order Not Found");
  expect(alert.textContent).not.toContain("Error:");
  expect(alert.getAttribute("aria-live")).toBe("assertive");
  expect(alert.classList.contains("bg-red-50")).toBe(true);
  expect(container.querySelector("details")).toBeNull();
  await click("Continue");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith("", undefined, true);
});

it("keeps informational alerts neutral and clears error presentation on the next prompt", async () => {
  state.currentRequest = { title: "  ERROR: Invalid item", type: "alert" };
  await render();
  expect(container.querySelector('[role="alert"]')).not.toBeNull();
  state.currentRequest = {
    title: "Printed label for PALLET-123",
    type: "alert",
    severity: "info",
  };
  await render();
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.textContent).toContain("Printed label for PALLET-123");
  state.currentRequest = { title: "Enter SKU", type: "input" };
  await render();
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.querySelector("input")).not.toBeNull();
});

it("does not treat error-looking text or diagnostics in a normal prompt as an alert", async () => {
  state.currentRequest = {
    title: "Error: this is a literal label",
    type: "input",
    details: "Query content: ordinary instructions",
  };
  await render();
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.textContent).toContain("Error: this is a literal label");
  state.currentRequest = {
    title: "Error: an informational example",
    type: "alert",
    severity: "info",
  };
  await render();
  expect(container.querySelector('[role="alert"]')).toBeNull();
});

it("supports configurable prompt labels above the card and removes the side icon", async () => {
  state.currentRequest = {
    title: "Expected: 12 cases",
    type: "input",
    prompt_label: "Receiving details",
    input_label: "Enter quantity",
  };
  await render();
  const card = container.querySelector('[aria-live="polite"]')!;
  expect(card.querySelector("svg")).toBeNull();
  expect(
    document.getElementById(card.getAttribute("aria-labelledby")!)!.textContent,
  ).toBe("Receiving details");
  expect(container.querySelector("label")!.textContent).toBe("Enter quantity");
  state.currentRequest = {
    title: "Confirm batch",
    type: "input",
    promptLabel: "Batch details",
  };
  await render();
  expect(container.textContent).toContain("Batch details");
  state.currentRequest = {
    title: "Enter SKU",
    type: "input",
    prompt_label: "",
  };
  await render();
  expect(container.textContent).not.toContain("Instructions");
  expect(container.textContent).not.toContain("Batch details");
});

it("hides all workflow controls while the server is processing in either layout", async () => {
  await render();
  state.currentRequest = null;
  await render();
  expect(container.querySelector("input")).toBeNull();
  expect(container.textContent).not.toContain("Continue");
  await key(document.body, "Enter");
  expect(mocks.sendInput).not.toHaveBeenCalled();
  await click("Open handset menu");
  await click("Use classic layout");
  expect(container.querySelector("input")).toBeNull();
  expect(container.textContent).toContain("Please wait");
  expect(container.textContent).not.toContain("Submit");
});

it("submits the ID of the prompt represented by its controls", async () => {
  state.currentRequest!.request_id = "scan-42";
  await render();
  const input = await type("SKU-42");
  await key(input, "Enter");
  expect(mocks.sendInput).toHaveBeenCalledExactlyOnceWith("SKU-42", "scan-42");
});

it("sends a typed or scanned value that reads like a command as text, not as the option", async () => {
  state.currentRequest = {
    title: "Scan serial 1 of 2",
    type: "input",
    options: ["back", "Undo last"],
  };
  await render();
  const input = await type("Undo last");
  await key(input, "Enter");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("Undo last", undefined);
  await click("Undo last");
  expect(mocks.sendInput).toHaveBeenLastCalledWith("Undo last", undefined, true);
});
