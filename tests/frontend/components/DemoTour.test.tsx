import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import DemoTour from "../../../gui/src/components/DemoTour";
import { TOUR_STEPS, type TourHint, type TourNotes } from "../../../gui/src/lib/demoTour";
import { http } from "../../../gui/src/lib/http";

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

/** A table page as DynamicTable draws it: the order number is a link and the rest of the row selects it. */
function list(column: string, value: string, { filter = null as string | null, selected = false, buttons = "" } = {}) {
  document.body.innerHTML = `<div data-page-canvas>${buttons}<table>
    <thead><tr><th><div>${column}</div><button id="filter"></button></th></tr></thead>
    <tbody><tr class="${selected ? "bg-indigo-50" : "bg-white hover:bg-indigo-50"}">
      <td><a>${value}</a></td><td>1</td><td id="cell">25 Dec 2026</td></tr></tbody></table></div>
    ${filter === null ? "" : `<div role="dialog" aria-label="Filter ${column}"><input value="${filter}"><button>Apply</button></div>`}`;
}
const goTo = (page: string) => window.history.replaceState(null, "", `/ui#/pages/${page}`);
const filteredBy = (value: string) => `?filters=${encodeURIComponent(JSON.stringify({ id: { type: "is-like", value } }))}`;

beforeEach(() => goTo("warehouse_control"));
afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

it("says what is coming, then explains the menu", () => {
  expect(hint("Welcome")).toMatchObject({ read: true, text: expect.stringContaining("More advanced workflows") });
  document.body.innerHTML = '<nav aria-label="Primary navigation"></nav>';
  expect(hint("Find your way around")).toMatchObject({ read: true, target: document.querySelector("nav") });
});

it("searches for a page, opens it, then clears the search", () => {
  const sidebar = (search: string) => {
    document.body.innerHTML = `<div><input aria-label="Search pages" value="${search}"><button>Clear</button></div>
      <nav aria-label="Primary navigation"><button aria-expanded="true">Receiving</button><button>Purchase Orders</button></nav>`;
  };
  sidebar("");
  expect(hint("Search for a page")).toMatchObject({ value: "Purchase Orders" });
  sidebar("Purchase Orders");
  const found = hint("Search for a page");
  expect(found.target?.textContent).toBe("Purchase Orders");
  goTo("purchase_orders");
  expect(hint("Search for a page", found.notes).target?.textContent).toBe("Clear");
  sidebar("");
  expect(step("Search for a page").next(found.notes!)).toBe("done");
});

it("opens each closed menu folder in turn, then the page inside", () => {
  const menu = (inbound: boolean, receiving: boolean) => {
    document.body.innerHTML = `<nav aria-label="Primary navigation">
      <button aria-expanded="${inbound}">Inbound</button>
      ${inbound ? `<button aria-expanded="${receiving}">Receiving</button>` : ""}
      ${receiving ? '<button id="page">Purchase Orders</button>' : ""}</nav>`;
  };
  const next = () => hint("Filter the list", { order: "PO-30012" }).target;
  menu(false, false);
  expect(next()?.textContent).toBe("Inbound");
  menu(true, false);
  expect(next()?.textContent).toBe("Receiving");
  menu(true, true);
  expect(next()?.id).toBe("page");
});

it("walks through a filter until the list is filtered", () => {
  const notes = { order: "PO-30012" };
  expect(hint("Filter the list").target).toBeNull();
  goTo("purchase_orders");
  list("Purchase Order", "PO-30012");
  expect(hint("Filter the list", notes).target?.id).toBe("filter");
  list("Purchase Order", "PO-30012", { filter: "" });
  expect(hint("Filter the list", notes)).toMatchObject({ value: "PO-30012" });
  list("Purchase Order", "PO-30012", { filter: "PO-30012" });
  expect(hint("Filter the list", notes).target?.textContent).toBe("Apply");
  goTo("purchase_orders" + filteredBy("PO-30012"));
  expect(hint("Filter the list", notes).read).toBe(true);
});

it("opens the visitor's own order, not somebody else's", () => {
  const notes = { order: "PO-30012" };
  goTo("purchase_orders");
  list("Purchase Order", "PO-30012");
  expect(hint("Look at the purchase order", notes).target?.textContent).toBe("PO-30012");
  list("Purchase Order", "PO-30011");
  expect(hint("Look at the purchase order", notes).target?.id).toBe("filter");
  goTo("purchase_order_lines?po_number=PO-30011&view=none");
  expect(hint("Look at the purchase order", notes).read).toBeUndefined();
  goTo("purchase_order_lines?po_number=PO-30012&view=none");
  expect(hint("Look at the purchase order", notes).read).toBe(true);
});

it("selects the order before pointing at its worksheet", () => {
  const notes = { order: "PO-30012" };
  const buttons = "<button>Print Receiving Worksheet</button>";
  goTo("purchase_orders");
  list("Purchase Order", "PO-30012");
  expect(hint("See the receiving worksheet", notes).target?.id).toBe("cell");
  // The buttons are also there when another row is selected.
  list("Purchase Order", "PO-30012", { buttons });
  expect(hint("See the receiving worksheet", notes).target?.id).toBe("cell");
  list("Purchase Order", "PO-30012", { buttons, selected: true });
  expect(hint("See the receiving worksheet", notes).target?.textContent).toBe("Print Receiving Worksheet");
  // On a narrow page the button is still there to be measured, but it is hidden.
  const narrow = `<div aria-hidden="true">${buttons}</div><button aria-haspopup="menu">Actions</button>`;
  list("Purchase Order", "PO-30012", { buttons: narrow, selected: true });
  expect(hint("See the receiving worksheet", notes).target?.textContent).toBe("Actions");
  list("Purchase Order", "PO-30012", { buttons: `${narrow}<div role="menu">${buttons}</div>`, selected: true });
  expect(hint("See the receiving worksheet", notes).target?.parentElement?.getAttribute("role")).toBe("menu");
  goTo("po_receiving_worksheet?po_number=PO-30012");
  expect(hint("See the receiving worksheet", notes).read).toBe(true);
});

it("explains the handset once it is open", () => {
  document.body.innerHTML = '<button title="Open Virtual Handset"></button>';
  expect(hint("The virtual handset").target?.title).toBe("Open Virtual Handset");
  expect(hint("Receive the delivery").target?.title).toBe("Open Virtual Handset");
  handset({});
  expect(hint("The virtual handset")).toMatchObject({ read: true, text: expect.stringContaining("scan barcodes") });
});

it("avoids the first menu's own Receive, which does not lead to receiving", () => {
  handset({ buttons: ["1 Inbound", "1 Receive"] });
  expect(hint("Receive the delivery").target?.textContent).toBe("1 Inbound");
  handset({ title: "Receive", buttons: ["5 Close Purchase Order", "Back"] });
  expect(hint("Receive the delivery").target?.textContent).toBe("Back");
});

it("points at the input until it is filled in, then at Continue", () => {
  const screen = { title: "Receive Purchase Order", prompt: "Enter or Scan PO Reference", buttons: ["Back", "Continue"] };
  const notes = { order: "PO-30012" };
  handset({ ...screen, input: "" });
  expect(hint("Receive the delivery", notes)).toMatchObject({ value: "PO-30012" });
  handset({ ...screen, input: "PO-30012" });
  expect(hint("Receive the delivery", notes).target?.textContent).toBe("Continue");
});

it("closes the order once everything has arrived, then moves on", () => {
  const title = "Receive Purchase Order";
  handset({ title, prompt: "Success: Receipt recorded", buttons: ["Continue"] });
  const { notes } = hint("Receive the delivery", { order: "PO-30012" });
  expect(notes).toEqual({ received: true });
  handset({ title, prompt: "Would you like to close PO PO-30012?", buttons: ["Yes", "No"] });
  expect(hint("Receive the delivery", notes).target?.textContent).toBe("Yes");
  handset({ title, prompt: "PO PO-30012 closed.", buttons: ["Continue"] });
  expect(hint("Receive the delivery", notes).target?.textContent).toBe("Continue");
  handset({ title, prompt: "Enter or Scan PO Reference", input: "", buttons: ["Continue"] });
  expect(step("Receive the delivery").next(notes!)).toBe("done");
});

it("remembers the pallet, finds it on the desktop and explains the suggested location", () => {
  handset({ title: "Receive Purchase Order", prompt: "Printed label for LP00000007 (job 3)", buttons: ["Continue"] });
  const { notes } = hint("Receive the delivery");
  expect(notes).toEqual({ pallet: "LP00000007" });
  goTo("stock_for_putaway");
  document.body.innerHTML = '<button title="Close Virtual Handset"></button>';
  expect(hint("Find it awaiting putaway", notes).target?.title).toBe("Close Virtual Handset");
  list("Container / LPN", "LP00000007", { filter: "" });
  expect(hint("Find it awaiting putaway", notes).value).toBe("LP00000007");
  goTo("stock_for_putaway" + filteredBy("LP00000007"));
  expect(hint("Find it awaiting putaway", notes).read).toBe(true);
  handset({ title: "Move Licence Plate", prompt: "Enter or Scan Container ID", input: "", buttons: ["Continue"] });
  expect(hint("Put it away", notes).value).toBe("LP00000007");
  handset({ title: "Move Licence Plate", prompt: "Enter New Location ID (Suggested: A01B02)", input: "" });
  expect(hint("Put it away", notes)).toMatchObject({ value: "A01B02", text: expect.stringContaining("Putaway Rules") });
});

describe("the card", () => {
  let container: HTMLDivElement;
  let root: Root;
  const click = (label: string) =>
    act(() => [...container.querySelectorAll("button")].find((b) => b.textContent === label)!.click());
  const openTour = async (onClose = vi.fn()) => {
    handset({ title: "Receive Purchase Order", prompt: "Enter or Scan PO Reference", input: "", buttons: ["Continue"] });
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    await act(async () => root.render(<DemoTour onClose={onClose} />));
  };
  /** The step is the one that receives the delivery, which is the ninth. */
  const goToReceiving = () => {
    for (let i = 0; i < 8; i++) {
      const button = [...container.querySelectorAll("button")].find((b) => /^(Next|Skip this step)$/.test(b.textContent!));
      act(() => button!.click());
    }
    expect(container.textContent).toContain("Step 9 of 12");
  };
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => {
    act(() => root.unmount());
    vi.useRealTimers();
  });

  it("uses the visitor's own order, can be skipped to the end, and can be closed", async () => {
    const post = vi.spyOn(http, "post").mockResolvedValue({ purchase_order: "PO-30012" });
    const close = vi.fn();
    await openTour(close);
    expect(post).toHaveBeenCalledWith("/demo/delivery");
    goToReceiving();
    click("Fill it in");
    expect(document.querySelector("input")!.value).toBe("PO-30012");
    act(() => void vi.advanceTimersByTime(300));
    expect(container.textContent).toContain("Choose Continue.");
    ["Skip this step", "Skip this step", "Skip this step", "Skip this step"].forEach(click);
    expect(container.textContent).toContain("Talk about your warehouse");
    act(() => container.querySelector<HTMLButtonElement>('[aria-label="End the tour"]')!.click());
    expect(close).toHaveBeenCalledOnce();
  });

  it("dims the page for something to read, and points an arrow at something to do", async () => {
    vi.spyOn(http, "post").mockResolvedValue({ purchase_order: "PO-30012" });
    // Everything has a size, so that it can be pointed at.
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(400, 300, 100, 40));
    await openTour();
    const nav = document.body.appendChild(document.createElement("nav"));
    nav.setAttribute("aria-label", "Primary navigation");
    const highlight = () => container.querySelector("[data-tour-highlight]")?.getAttribute("data-tour-highlight");
    const arrow = () => container.querySelector("[data-tour-arrow]");
    click("Next");
    expect(highlight()).toBe("spotlight");
    expect(arrow()).toBeNull();
    for (let i = 0; i < 7; i++) {
      const button = [...container.querySelectorAll("button")].find((b) => /^(Next|Skip this step)$/.test(b.textContent!));
      act(() => button!.click());
    }
    expect(highlight()).toBe("outline");
    expect(arrow()?.textContent).toBe("Type here");
    click("Fill it in");
    act(() => void vi.advanceTimersByTime(300));
    expect(arrow()?.textContent).toBe("Click here");
  });

  it("puts the arrow below a column's filter, and beside a menu entry, so it covers neither", async () => {
    vi.spyOn(http, "post").mockResolvedValue({ purchase_order: "PO-30012" });
    await openTour();
    const rects = new Map<Element, DOMRect>();
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return rects.get(this) ?? new DOMRect(0, 0, window.innerWidth, window.innerHeight);
    });
    const page = document.body.appendChild(document.createElement("div"));
    page.innerHTML = `<nav aria-label="Primary navigation"><button aria-expanded="false">Inbound</button></nav>
      <div data-page-canvas><table><thead><tr><th>Purchase Order<button></button></th></tr></thead></table></div>`;
    rects.set(page.querySelector("nav")!, new DOMRect(0, 0, 200, 700));
    rects.set(page.querySelector("nav button")!, new DOMRect(0, 200, 200, 40));
    rects.set(page.querySelector("tr")!, new DOMRect(210, 100, 700, 50));
    rects.set(page.querySelector("th button")!, new DOMRect(400, 110, 30, 30));
    const side = () => container.querySelector("[data-tour-arrow]")?.getAttribute("data-tour-arrow");
    ["Next", "Next", "Skip this step"].forEach(click);
    expect(container.textContent).toContain("To get to Purchase Orders, open Inbound in the menu.");
    expect(side()).toBe("right");
    goTo("purchase_orders");
    act(() => void vi.advanceTimersByTime(300));
    expect(container.textContent).toContain("Open the filter beside Purchase Order");
    expect(side()).toBe("below");
  });

  it("falls back to the shared order", async () => {
    vi.spyOn(http, "post").mockRejectedValue(new Error("offline"));
    await openTour();
    goToReceiving();
    expect(container.textContent).toContain("PO-10490");
  });

  it("does not close an open filter when it is pressed", async () => {
    vi.spyOn(http, "post").mockResolvedValue({ purchase_order: "PO-30012" });
    await openTour();
    const pressedOutside = vi.fn();
    document.addEventListener("mousedown", pressedOutside);
    container.querySelector("section")!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    document.removeEventListener("mousedown", pressedOutside);
    expect(pressedOutside).not.toHaveBeenCalled();
  });
});
