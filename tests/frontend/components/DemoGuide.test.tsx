import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import DemoGuide, {
  isDemoVisitor,
  rememberDemoGuideClosed,
  wasDemoGuideClosed,
} from "../../../gui/src/components/DemoGuide";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
const person = (id: number, email: string | null) => ({ id, email }) as any;
let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  sessionStorage.clear();
  container = document.body.appendChild(document.createElement("div"));
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

it("is only for visitors to the public demo", () => {
  expect(isDemoVisitor(person(1, "1a2b3c4d@visitor.invalid"))).toBe(true);
  expect(isDemoVisitor(person(2, "owner@example.com"))).toBe(false);
  expect(isDemoVisitor(person(3, null))).toBe(false);
  expect(isDemoVisitor(null)).toBe(false);
});

it("stays closed for the same visitor and opens for the next", () => {
  rememberDemoGuideClosed(person(1, null));
  expect(wasDemoGuideClosed(person(1, null))).toBe(true);
  expect(wasDemoGuideClosed(person(2, null))).toBe(false);
});

it("links to the guide and starts the tour", () => {
  const startTour = vi.fn();
  act(() => root.render(<DemoGuide onStartTour={startTour} onClose={vi.fn()} />));
  const guide = [...container.querySelectorAll("a")].find((a) => a.textContent?.includes("getting started guide"));
  expect(guide?.href).toBe("https://warehousetogether.com/docs/first-steps/");
  expect(guide?.target).toBe("_blank");
  expect(container.textContent).toContain("We recommend you use a desktop for this.");
  expect(container.innerHTML).not.toContain("mailto:");
  const button = [...container.querySelectorAll("button")].find((b) => b.textContent?.includes("Show me, click by click"));
  act(() => button!.click());
  expect(startTour).toHaveBeenCalledOnce();
});
