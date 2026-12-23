import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Operations from "../../../gui/src/modules/Operations";

const { get, post, confirm, jobs } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  confirm: vi.fn(),
  jobs: vi.fn(),
}));
vi.mock("../../../gui/src/lib/http", () => ({ http: { get, post } }));
vi.mock("../../../gui/src/lib/api", () => ({
  listSchedulerJobs: jobs,
  runSchedulerJob: vi.fn(),
}));
vi.mock("../../../gui/src/lib/dialogs", () => ({ confirmDialog: confirm }));
(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let host: HTMLDivElement;
const click = async (text: string) => {
  const button = Array.from(host.querySelectorAll("button")).find(
    (b) => b.textContent === text,
  );
  expect(button).toBeTruthy();
  await act(async () => button!.click());
};
beforeEach(async () => {
  vi.resetAllMocks();
  jobs.mockResolvedValue([
    {
      id: "allocation",
      consecutive_failures: 2,
      history: [
        {
          error: "ValueError",
          duration_ms: 45,
          started: "2026-12-17T10:00:00Z",
        },
      ],
    },
  ]);
  get.mockImplementation(async (url: string) => {
    if (url.endsWith("/handset")) return { available: true };
    if (url.endsWith("/integrity"))
      return [
        {
          rule: "Stock reserved above on-hand",
          count: 1,
          examples: [{ id: "123", actual: "9", expected: "6" }],
        },
      ];
    return {
      metrics: { "Open tasks": 7 },
      alerts: [],
      checked: "2026-12-17T10:00:00Z",
      prints: [{ id: "31", printer: 1, copies: 2, status: "processing" }],
    };
  });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(<Operations />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it("surfaces failures and runs heavy checks only when requested", async () => {
  expect(host.textContent).toContain("Open tasks");
  expect(host.textContent).toContain("Check scheduled work");
  expect(get).not.toHaveBeenCalledWith("/gui/admin/operations/integrity");
  await click("Scheduler");
  expect(host.textContent).toContain("ValueError");
  await click("Integrity");
  await click("Run checks");
  expect(host.textContent).toContain("1 flagged");
  expect(host.textContent).toContain("123");
  expect(post).not.toHaveBeenCalled();
});
it("requires physical checks before a replacement and sends the observed status", async () => {
  confirm.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
  post.mockResolvedValue({ replacement: "32" });
  await click("Authorise reprint");
  expect(post).not.toHaveBeenCalled();
  await click("Authorise reprint");
  expect(post).toHaveBeenCalledWith("/gui/admin/operations/prints/31", {
    checked: true,
    action: "replace",
    status: "processing",
  });
  expect(host.textContent).toContain("Queued replacement #32");
});
