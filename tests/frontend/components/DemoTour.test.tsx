import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import DemoTour from "../../../gui/src/components/DemoTour";
import { TOUR_STEPS, type TourHint, type TourNotes } from "../../../gui/src/lib/demoTour";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
const step = (title: string) => TOUR_STEPS.find((item) => item.title === title)!;
const hint = (title: string, notes: TourNotes = {}) => step(title).next(notes) as TourHint;

/** The handset as ExperimentalHandset draws it. */
function handset({ title = "Menu", prompt = "", input = null as string | null, buttons = [] as string[], error = false }) {
  document.body.innerHTML = `
    <section aria-label="Handset terminal"><h1>${title}</h1>
      <div id="a-prompt" ${error ? 'role="alert"' : ""}>${prompt}</div>
      ${input === null ? "" : `<form><div><input value="${input}"></div></form>`}
      ${buttons.map((label) => `<button>${label}</button>`).join("")}
    </section>`;
}

beforeEach(() => window.history.replaceState(null, "", "/ui#/pages/warehouse_control"));
afterEach(() => {
  document.body.innerHTML = "";
});

it("opens each closed menu folder in turn, then the page inside", () => {
  const menu = (pick: boolean, orders: boolean) => {
    document.body.innerHTML = `<nav aria-label="Primary navigation">
      <button aria-expanded="${pick}">Pick</button>
      ${pick ? `<button aria-expanded="${orders}">Orders</button>` : ""}
      ${orders ? '<button id="page">Orders</button>' : ""}</nav>`;
  };
  menu(false, false);
  expect(hint("Open an order").target?.textContent).toBe("Pick");
  menu(true, false);
  expect(hint("Open an order").target?.getAttribute("aria-expanded")).toBe("false");
  menu(true, true);
  expect(hint("Open an order").target?.id).toBe("page");
  window.history.replaceState(null, "", "/ui#/pages/order_lines?Order_ID=SO-1");
  expect(step("Open an order").next({})).toBe("done");
});

it("asks for the handset when it is closed", () => {
  document.body.innerHTML = '<button title="Open Virtual Handset"></button>';
  expect(hint("Receive a delivery").target?.title).toBe("Open Virtual Handset");
});

it("avoids the first menu's own Receive, which does not lead to receiving", () => {
  handset({ buttons: ["1 Inbound", "1 Receive"] });
  expect(hint("Receive a delivery").target?.textContent).toBe("1 Inbound");
  handset({ title: "Receive", buttons: ["5 Close Purchase Order", "Back"] });
  expect(hint("Receive a delivery").target?.textContent).toBe("Back");
});

it("points at the input until it is filled in, then at Continue", () => {
  const screen = { title: "Receive Purchase Order", prompt: "Enter or Scan PO Reference", buttons: ["Back", "Continue"] };
  handset({ ...screen, input: "" });
  expect(hint("Receive a delivery")).toMatchObject({ value: "PO-10490" });
  handset({ ...screen, input: "PO-10490" });
  expect(hint("Receive a delivery").target?.textContent).toBe("Continue");
});

it("remembers the pallet it labelled and uses the suggested location", () => {
  handset({ title: "Receive Purchase Order", prompt: "Printed label for LP00000007 (job 3)", buttons: ["Continue"] });
  const { notes } = hint("Receive a delivery");
  expect(notes).toEqual({ pallet: "LP00000007" });
  handset({ title: "Move License Plate", prompt: "Enter or Scan Container ID", input: "", buttons: ["Continue"] });
  expect(hint("Put it away", notes).value).toBe("LP00000007");
  handset({ title: "Move License Plate", prompt: "Enter New Location ID (Suggested: A01B02)", input: "" });
  expect(hint("Put it away", notes).value).toBe("A01B02");
});

it("fills in the value, can be skipped to the end, and can be closed", () => {
  vi.useFakeTimers();
  handset({ title: "Receive Purchase Order", prompt: "Enter or Scan PO Reference", input: "", buttons: ["Continue"] });
  const container = document.body.appendChild(document.createElement("div"));
  const root: Root = createRoot(container);
  const close = vi.fn();
  const click = (label: string) =>
    act(() => [...container.querySelectorAll("button")].find((b) => b.textContent === label)!.click());
  act(() => root.render(<DemoTour onClose={close} />));
  click("Skip this step");
  click("Next");
  expect(container.textContent).toContain("Step 3 of 6");
  click("Fill it in");
  expect(document.querySelector("input")!.value).toBe("PO-10490");
  act(() => void vi.advanceTimersByTime(300));
  expect(container.textContent).toContain("Choose Continue.");
  ["Skip this step", "Skip this step", "Skip this step", "Next"].forEach(click);
  expect(container.textContent).toContain("Talk about your warehouse");
  act(() => container.querySelector<HTMLButtonElement>('[aria-label="End the tour"]')!.click());
  expect(close).toHaveBeenCalledOnce();
  act(() => root.unmount());
  vi.useRealTimers();
});
