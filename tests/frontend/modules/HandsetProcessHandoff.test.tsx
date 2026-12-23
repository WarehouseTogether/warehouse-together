import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../../gui/src/lib/http", () => ({ http: { get } }));
vi.mock("../../../gui/src/components/core/Modal", () => ({
  Modal: ({ title, children, footer }: any) => (
    <div>
      <h2>{title}</h2>
      {children}
      {footer}
    </div>
  ),
}));
import HandsetProcessHandoff, {
  handsetMenuLabel,
  type HandsetHandoffStep,
} from "../../../gui/src/modules/HandsetProcessHandoff";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
const open = vi.fn();
const step = {
  label: "Receive Purchase Order",
  processKey: "inbound.receive_purchase_order",
};
const install = (id: number, overrides: any = {}) => ({
  id,
  active: true,
  display_name: "PO Receive",
  menu_path: "1. Inbound/1. Receive/1. Purchase Order Receive",
  process: {
    active: true,
    process_key: step.processKey,
    script_location: "Receive/receive_purchase_order.py",
  },
  ...overrides,
});
async function render(
  nextStep: HandsetHandoffStep = step,
  token: string | null = "private-handset-token",
) {
  await act(async () => {
    root.render(
      <HandsetProcessHandoff
        step={nextStep}
        handsetToken={token}
        onClose={() => {}}
        onOpenHandset={open}
      />,
    );
  });
}
async function click(text: string) {
  const button = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent?.includes(text),
  )!;
  expect(button).toBeTruthy();
  await act(async () => button.click());
}
beforeEach(() => {
  get.mockReset();
  open.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

describe("handset process handoff", () => {
  it("uses the authorized list and shows actual menu labels before launching the selected installation", async () => {
    get.mockResolvedValue([
      install(12),
      install(13, {
        display_name: "Customer Returns",
        menu_path: "1. Inbound/3. Returns/1. Receive Return",
      }),
      install(14, { active: false, display_name: "Disabled" }),
      install(15, {
        display_name: "Inactive definition",
        process: { active: false, process_key: step.processKey },
      }),
      install(16, {
        display_name: "Unrelated",
        process: { active: true, process_key: "other.key" },
      }),
    ]);
    await render();
    expect(get).toHaveBeenCalledWith(
      "/handset/user/self/process-installs",
      expect.objectContaining({
        headers: { "X-Handset-Token": "private-handset-token" },
        signal: expect.any(AbortSignal),
      }),
    );
    expect(container.textContent).toContain(
      "1. Inbound / 1. Receive / 1. PO Receive",
    );
    expect(container.textContent).toContain("Open Customer Returns");
    expect(container.textContent).not.toContain("Disabled");
    expect(container.textContent).not.toContain("Inactive definition");
    expect(container.textContent).not.toContain("Unrelated");
    expect(open).not.toHaveBeenCalled();
    await click("Open PO Receive");
    expect(open).toHaveBeenCalledWith(12);
  });

  it("resolves a process without a stable key by its configured script path", async () => {
    get.mockResolvedValue([
      install(21, {
        display_name: "Blind Receive",
        process: {
          active: true,
          process_key: null,
          script_location: "Receive/BlindReceive.py",
        },
      }),
    ]);
    await render({
      label: "Blind Receive",
      scriptLocation: "Receive/BlindReceive.py",
    });
    await click("Open Blind Receive");
    expect(open).toHaveBeenCalledWith(21);
  });

  it("supports an older installation with no process key without matching a different keyed process", async () => {
    get.mockResolvedValue([
      install(26, {
        display_name: "ASN Receiving",
        process: {
          active: true,
          process_key: null,
          script_location: "Receive/receive_asn.py",
        },
      }),
      install(27, {
        display_name: "Custom ASN",
        process: {
          active: true,
          process_key: "custom.asn",
          script_location: "Receive/receive_asn.py",
        },
      }),
    ]);
    await render({
      label: "Receive ASN",
      processKey: "inbound.receive_asn",
      scriptLocation: "Receive/receive_asn.py",
    });
    expect(container.textContent).not.toContain("Custom ASN");
    await click("Open ASN Receiving");
    expect(open).toHaveBeenCalledWith(26);
  });

  it("shows unavailable access clearly and can open the regular menu without launching anything", async () => {
    get.mockResolvedValue([]);
    await render();
    expect(container.textContent).toContain(
      "No matching handset process is available for your account",
    );
    await click("Open handset menu");
    expect(open).toHaveBeenCalledWith();
  });

  it("shows a loading failure distinctly from no access and supports retry", async () => {
    get
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce([install(12)]);
    await render();
    expect(container.querySelector('[role="alert"]')?.textContent).toContain(
      "Could not load",
    );
    expect(container.textContent).not.toContain("No matching handset process");
    await click("Try again");
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(container.textContent).toContain("Open PO Receive");
  });

  it("never sends a request without a handset token", async () => {
    await render(step, null);
    expect(get).not.toHaveBeenCalled();
    expect(container.textContent).toContain("No matching handset process");
  });

  it("ignores an older result after another step is selected", async () => {
    let resolveOld!: (value: any) => void;
    get
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveOld = resolve;
          }),
      )
      .mockResolvedValueOnce([]);
    await render();
    expect(container.querySelector('[role="status"]')?.textContent).toContain(
      "Loading",
    );
    await render({ label: "ASN receiving", processKey: "inbound.receive_asn" });
    await act(async () => resolveOld([install(12)]));
    expect(container.textContent).not.toContain("Open PO Receive");
    expect(container.textContent).toContain("No matching handset process");
  });

  it("retains explicit numbered names and handles an installation at the menu root", () => {
    expect(
      handsetMenuLabel(
        install(1, {
          display_name: "7. Custom",
          menu_path: "Receive/2. Old label",
        }),
      ),
    ).toBe("Receive / 7. Custom");
    expect(handsetMenuLabel(install(2, { menu_path: null }))).toBe(
      "PO Receive",
    );
  });
});
