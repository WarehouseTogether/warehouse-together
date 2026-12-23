import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { list, detail, control } = vi.hoisted(() => ({
  list: vi.fn(),
  detail: vi.fn(),
  control: vi.fn(),
}));
vi.mock("../../../gui/src/lib/handsetSessions", () => ({
  listHandsetSessions: list,
  getHandsetSession: detail,
  controlHandsetSession: control,
}));
import HandsetSessions from "../../../gui/src/modules/HandsetSessions";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
const session = {
  id: "session-a",
  username: "Operator A",
  user_id: 12,
  status: "active",
  connected: true,
  title: "Picking",
  created_at: 1,
  updated_at: 10,
  debug_until: 0,
  unknown_operations: [],
  current_request: {
    request_id: "p2",
    type: "input",
    title: "Scan destination",
  },
};
const events = [
  {
    seq: 1,
    at: 1,
    kind: "prompt",
    level: "info",
    data: {
      header: "Picking",
      request: { request_id: "p1", type: "input", title: "Scan source" },
    },
  },
  {
    seq: 2,
    at: 2,
    kind: "response_accepted",
    level: "info",
    data: { request_id: "p1", input: "BIN-42" },
  },
  {
    seq: 3,
    at: 3,
    kind: "exception",
    level: "error",
    data: {
      message: "Invalid container",
      stack: "pick.py:123\nValueError: Invalid container",
    },
  },
];
const fixture = { session, events, has_older: false };
const buttons = () =>
  Array.from(container.querySelectorAll<HTMLButtonElement>("button"));
async function click(text: string) {
  const button = buttons().find((b) => b.textContent?.includes(text));
  expect(button).toBeTruthy();
  await act(async () => button!.click());
}
async function open() {
  await act(async () => root.render(<HandsetSessions />));
  await click("Operator A");
}
beforeEach(() => {
  vi.resetAllMocks();
  list.mockResolvedValue({ sessions: [session], recording_dropped: 0 });
  detail.mockResolvedValue(fixture);
  control.mockResolvedValue({ session });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe("Handheld support inspector", () => {
  it("shows an error instead of crashing on an incomplete session response", async () => {
    detail.mockResolvedValue({ sessions: [] });
    await open();
    expect(container.textContent).toContain("incomplete information");
    expect(control).not.toHaveBeenCalled();
  });
  it("replays a submitted response without running an operator action", async () => {
    await open();
    expect(container.textContent).toContain("Scan destination");
    await click("BIN-42");
    expect(container.textContent).toContain("Scan source");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Recorded input"]',
    )!;
    expect(input.value).toBe("BIN-42");
    expect(input.readOnly).toBe(true);
    expect(control).not.toHaveBeenCalled();
    await click("Live");
    expect(container.textContent).toContain("Scan destination");
  });
  it("shows full code diagnostics for a selected error", async () => {
    await open();
    await click("Invalid container");
    expect(container.querySelector("details pre")?.textContent).toContain(
      "pick.py:123",
    );
    expect(control).not.toHaveBeenCalled();
  });
  it("requires a concrete reset confirmation and sends a unique command", async () => {
    await open();
    await click("Reset to menu");
    expect(control).not.toHaveBeenCalled();
    expect(container.querySelector('[role="dialog"]')?.textContent).toContain(
      "Committed warehouse work",
    );
    await click("Confirm reset");
    expect(control).toHaveBeenCalledWith(
      "session-a",
      "reset",
      expect.any(String),
      undefined,
    );
  });
  it("enables detailed logging only for the selected session", async () => {
    await open();
    await click("Detailed logging");
    expect(control).toHaveBeenCalledWith(
      "session-a",
      "debug_on",
      expect.any(String),
      undefined,
    );
  });
  it("disables recovery controls when a refresh fails", async () => {
    await open();
    list.mockRejectedValue(new Error("Session service offline"));
    const refresh = container.querySelector<HTMLButtonElement>(
      'button[title="Refresh"]',
    )!;
    await act(async () => refresh.click());
    expect(container.textContent).toContain("Session service offline");
    expect(
      buttons().find((b) => b.textContent === "Reset to menu")?.disabled,
    ).toBe(true);
    expect(
      buttons().find((b) => b.textContent === "End session")?.disabled,
    ).toBe(true);
  });
  it("requires a recorded outcome review before recovering uncertain work", async () => {
    detail.mockResolvedValue({
      ...fixture,
      session: {
        ...session,
        status: "recovery_required",
        unknown_operations: [{ request_id: "req-42" }],
      },
    });
    await open();
    await click("Reset to menu");
    expect(container.querySelector('[role="dialog"]')?.textContent).toContain(
      "req-42",
    );
    expect(
      buttons().find((b) => b.textContent === "Confirm reset")?.disabled,
    ).toBe(true);
    expect(control).not.toHaveBeenCalled();
  });
  it("shows historical sessions without allowing recovery", async () => {
    detail.mockResolvedValue({
      ...fixture,
      session: { ...session, status: "ended" },
    });
    await open();
    expect(
      buttons().find((b) => b.textContent === "Reset to menu")?.disabled,
    ).toBe(true);
    await click("BIN-42");
    expect(
      container.querySelector<HTMLInputElement>(
        'input[aria-label="Recorded input"]',
      )?.value,
    ).toBe("BIN-42");
  });
});
