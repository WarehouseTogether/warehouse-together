import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../../gui/src/lib/http", () => ({ http }));
import UsageReportNotice from "../../../gui/src/components/UsageReportNotice";
import UsageReports from "../../../gui/src/modules/UsageReports";

const status = {
  blocked_by: null,
  on: true,
  show_notice: true,
  installation_id: null,
  sent_at: null,
  sent: null,
  next_report: { version: "1.2.3" },
};
let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  http.get.mockReset().mockResolvedValue(status);
  http.post.mockReset().mockResolvedValue({ on: true });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});
const render = (node: React.ReactNode) => act(async () => root.render(node));
const click = (text: string) =>
  act(async () => [...container.querySelectorAll("button")].find((item) => item.textContent === text)!.click());
const posts = () => http.post.mock.calls.map(([url]) => url.split("/").pop());

it("tells the server the notice was seen and closes when reports are turned off", async () => {
  await render(<UsageReportNotice />);
  expect(posts()).toEqual(["notice-shown"]);
  expect(container.querySelector("a")!.getAttribute("href")).toContain("admin_usage_reports");
  await click("Turn off");
  expect(posts()).toEqual(["notice-shown", "off"]);
  expect(container.innerHTML).toBe("");
});

it("stays open when the choice could not be saved", async () => {
  await render(<UsageReportNotice />);
  http.post.mockRejectedValue(new Error("offline"));
  await click("Turn off");
  expect(container.textContent).toContain("not saved");
});

it("shows no notice, and reports none as seen, when there is nothing to say", async () => {
  http.get.mockResolvedValue({ ...status, show_notice: false });
  await render(<UsageReportNotice />);
  expect(container.innerHTML).toBe("");
  expect(http.post).not.toHaveBeenCalled();
});

it("shows the exact report and turns it off", async () => {
  await render(<UsageReports />);
  expect(container.textContent).toContain("Usage reports are on.");
  expect(container.textContent).toContain('"version": "1.2.3"');
  http.get.mockResolvedValue({ ...status, on: false });
  await click("Turn off");
  expect(posts()).toEqual(["off"]);
  expect(container.textContent).toContain("Usage reports are off.");
});

it("offers no switch where reports can never be sent", async () => {
  http.get.mockResolvedValue({ ...status, on: false, blocked_by: "environment" });
  await render(<UsageReports />);
  expect(container.textContent).toContain("WT_USAGE_REPORTS");
  expect(container.querySelector("button")).toBeNull();
});
