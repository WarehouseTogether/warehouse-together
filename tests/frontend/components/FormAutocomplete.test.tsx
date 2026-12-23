import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
vi.mock("../../../gui/src/lib/api", () => ({
  fetchAutocomplete: vi.fn(),
  fetchLookup: vi.fn(),
}));
import { fetchLookup } from "../../../gui/src/lib/api";
import { FormAutocomplete } from "../../../gui/src/components/core/FormAutocomplete";
(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let container: HTMLDivElement;
let root: Root;
const changed = vi.fn();
const defaults = {
  id: "location",
  name: "location_id",
  label: "Location",
  value: "",
  lookupSource: "locations",
  className: "",
  menuClassName: "",
  messageClassName: "",
  onChange: changed,
};
const render = async (props = {}) => {
  await act(async () =>
    root.render(<FormAutocomplete {...defaults} {...props} />),
  );
};
const input = () => container.querySelector("input")!;
const type = (value: string) =>
  act(() => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input(), value);
    input().dispatchEvent(new Event("input", { bubbles: true }));
  });
const tick = () =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(250);
  });
const key = (value: string) =>
  act(() =>
    input().dispatchEvent(
      new KeyboardEvent("keydown", { key: value, bubbles: true }),
    ),
  );
beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(fetchLookup).mockResolvedValue([]);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.resetAllMocks();
  vi.useRealTimers();
});

it("searches the server for a late record and submits its ID after keyboard selection", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([
    { id: "LOC-1240", name: "Last configured location" },
  ]);
  await render();
  type("LOC-1240");
  expect(container.textContent).toContain("Searching");
  await tick();
  expect(fetchLookup).toHaveBeenLastCalledWith(
    "locations",
    "LOC-1240",
    8,
    undefined,
  );
  // A single search result is still a deliberate selection, not a silent substitution.
  expect(changed).toHaveBeenLastCalledWith("");
  key("ArrowDown");
  expect(input().getAttribute("aria-activedescendant")).toBe(
    "location-options-0",
  );
  key("Enter");
  expect(changed).toHaveBeenLastCalledWith("LOC-1240");
  expect(input().value).toBe("Last configured location");
  expect(input().getAttribute("aria-expanded")).toBe("false");
});

it("ignores older responses, including a previous query that had one match", async () => {
  let old!: (items: any[]) => void;
  vi.mocked(fetchLookup).mockImplementation((_source, term) =>
    term === "old"
      ? new Promise((resolve) => {
          old = resolve;
        })
      : Promise.resolve([{ id: "new-id", name: "New match" }]),
  );
  await render();
  type("old");
  await tick();
  type("new");
  await tick();
  await act(async () => old([{ id: "old-id", name: "Old match" }]));
  expect(container.textContent).toContain("New match");
  expect(container.textContent).not.toContain("Old match");
  expect(input().value).toBe("new");
  key("ArrowDown");
  key("Enter");
  expect(changed).toHaveBeenLastCalledWith("new-id");
});

it("shows failed search, supports retry, and distinguishes no matches", async () => {
  vi.mocked(fetchLookup)
    .mockRejectedValueOnce(new Error("network unavailable"))
    .mockResolvedValue([]);
  await render();
  type("missing");
  await tick();
  expect(container.querySelector('[role="alert"]')?.textContent).toContain(
    "Unable to load matches",
  );
  await act(async () => container.querySelector("button")!.click());
  await tick();
  expect(container.querySelector('[role="status"]')?.textContent).toBe(
    "No matches found.",
  );
  expect(container.querySelector('[role="alert"]')).toBeNull();
});

it("keeps current labels and IDs intact on focus and does not search read-only values", async () => {
  await render({
    value: 1240,
    initialDisplay: "Existing location",
    readOnly: true,
  });
  expect(input().value).toBe("Existing location");
  act(() => input().focus());
  await tick();
  expect(fetchLookup).not.toHaveBeenCalled();
  expect(changed).not.toHaveBeenCalled();
});

it("does not reopen a dismissed search when a pending response arrives", async () => {
  let resolve!: (items: any[]) => void;
  vi.mocked(fetchLookup).mockReturnValue(
    new Promise((done) => {
      resolve = done;
    }),
  );
  await render();
  type("late");
  await tick();
  key("Escape");
  await act(async () => resolve([{ id: "late", name: "Late match" }]));
  expect(container.querySelector('[role="listbox"]')).toBeNull();
  expect(input().getAttribute("aria-expanded")).toBe("false");
});

it("isolates eligibility parameters and discards a result from the previous context", async () => {
  let resolve!: (items: any[]) => void;
  vi.mocked(fetchLookup).mockReturnValue(
    new Promise((done) => {
      resolve = done;
    }),
  );
  await render({
    lookupSource: "owners_active_for_order",
    lookupParams: { order_id: "ORDER-A" },
  });
  type("owner");
  await tick();
  expect(fetchLookup).toHaveBeenLastCalledWith(
    "owners_active_for_order",
    "owner",
    8,
    { order_id: "ORDER-A" },
  );
  await render({
    lookupSource: "owners_active_for_order",
    lookupParams: { order_id: "ORDER-B" },
  });
  await act(async () =>
    resolve([{ id: "OWNER-A", name: "Wrong client owner" }]),
  );
  expect(container.textContent).not.toContain("Wrong client owner");
  expect(input().value).toBe("");
  expect(changed).toHaveBeenLastCalledWith("");
});

it("cancels initial singleton selection after someone starts searching", async () => {
  let initial!: (items: any[]) => void;
  vi.mocked(fetchLookup).mockImplementation((_source, term) =>
    term === ""
      ? new Promise((done) => {
          initial = done;
        })
      : Promise.resolve([{ id: "TYPED", name: "Typed match" }]),
  );
  await render({ required: true });
  type("Typed");
  await tick();
  await act(async () => initial([{ id: "ONLY", name: "Old only choice" }]));
  expect(input().value).toBe("Typed");
  expect(changed).not.toHaveBeenCalledWith("ONLY");
});

it("preserves required singleton selection and warns when a search fills the result limit", async () => {
  vi.mocked(fetchLookup).mockResolvedValueOnce([
    { id: "ONLY", name: "Only eligible owner" },
  ]);
  await render({ required: true });
  expect(changed).toHaveBeenLastCalledWith("ONLY");
  expect(input().value).toBe("Only eligible owner");
  vi.mocked(fetchLookup).mockResolvedValue(
    Array.from({ length: 8 }, (_, i) => ({ id: i, name: `Location ${i}` })),
  );
  type("Location");
  await tick();
  expect(container.textContent).toContain("Keep typing to narrow your search");
});

it("does not replace an externally loaded value when the initial singleton lookup finishes later", async () => {
  let resolve!: (items: any[]) => void;
  vi.mocked(fetchLookup).mockReturnValue(
    new Promise((done) => {
      resolve = done;
    }),
  );
  await render({ required: true });
  await render({
    required: true,
    value: "SAVED",
    initialDisplay: "Previously selected location",
  });
  await act(async () =>
    resolve([{ id: "ONLY", name: "Only result in a changed dataset" }]),
  );
  expect(input().value).toBe("Previously selected location");
  expect(changed).not.toHaveBeenCalled();
});


it("shows every loaded option on focus without an extra link, and searches beyond them", async () => {
  const initialOptions = Array.from({ length: 20 }, (_, index) => ({
    value: `LOC-${index}`, label: `Location ${index}`,
  }));
  await render({ initialOptions });
  act(() => input().focus());
  expect(container.querySelectorAll('[role="option"]')).toHaveLength(20);
  expect(container.textContent).not.toContain("Search all options");
  expect(fetchLookup).not.toHaveBeenCalled();
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "LOC-1240", name: "Later location" }]);
  type("1240");
  await tick();
  expect(container.querySelectorAll('[role="option"]')).toHaveLength(1);
  key("ArrowDown");
  key("Enter");
  expect(changed).toHaveBeenLastCalledWith("LOC-1240");
});

it("keeps dialog options outside clipped content while preserving selection and Escape handling", async () => {
  const { DialogOverlay } = await import("../../../gui/src/components/core/DialogOverlay");
  const close = vi.fn();
  await act(async () => root.render(
    <DialogOverlay label="Form dialog" onClose={close}>
      <div data-testid="clipped-content" style={{ overflow: "hidden" }}>
        <FormAutocomplete {...defaults} initialOptions={Array.from({ length: 20 }, (_, i) => ({ value: `LOC-${i}`, label: `Location ${i}` }))} />
      </div>
    </DialogOverlay>
  ));
  const field = document.querySelector<HTMLInputElement>('input[name="location_id"]')!;
  vi.spyOn(field, 'getBoundingClientRect').mockReturnValue({ top: 650, bottom: 684, left: 100, right: 400, width: 300, height: 34, x: 100, y: 650, toJSON: () => ({}) });
  act(() => field.focus());
  const menu = document.querySelector<HTMLElement>('[role="listbox"]')!;
  expect(menu.parentElement).toBe(document.querySelector('[role="dialog"]'));
  expect(menu.closest('[data-testid="clipped-content"]')).toBeNull();
  expect(menu.style.position).toBe('fixed');
  expect(menu.style.width).toBe('300px');
  expect(menu.style.transform).toBe('translateY(-100%)');
  act(() => field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })));
  expect(document.querySelector('[role="listbox"]')).toBeNull();
  expect(close).not.toHaveBeenCalled();
  act(() => field.blur());
  act(() => field.focus());
  act(() => document.querySelector('[role="option"]')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })));
  expect(changed).toHaveBeenLastCalledWith('LOC-0');
  expect(document.activeElement).toBe(field);
});

it("selects the only match with Enter, and never guesses between several", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "EARLY", name: "Early shift" }]);
  await render();
  type("Ear");
  await tick();
  key("Enter");
  expect(changed).toHaveBeenLastCalledWith("EARLY");
  expect(input().value).toBe("Early shift");
  changed.mockClear();
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "EARLY", name: "Early" }, { id: "EARLY2", name: "Early 2" }]);
  type("Ear");
  await tick();
  key("Enter");
  expect(changed.mock.calls.every(([value]) => value === "")).toBe(true);
});

it("accepts a fully typed name on leaving the field, but not part of one", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "EARLY", name: "Early" }, { id: "EARLY2", name: "Early 2" }]);
  await render();
  act(() => input().focus());
  type("Earl");
  await tick();
  act(() => input().blur());
  expect(changed.mock.calls.every(([value]) => value === "")).toBe(true);
  act(() => input().focus());
  type("early");
  await tick();
  act(() => input().blur());
  expect(changed).toHaveBeenLastCalledWith("EARLY");
  expect(input().value).toBe("Early");
});

const leave = () => act(() => { input().dispatchEvent(new FocusEvent("focusout", { bubbles: true })); });

it("takes the only match when the box is left, even before it has loaded", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "PICK", name: "Pickers" }]);
  const unmatched = vi.fn();
  await render({ onUnmatched: unmatched });
  type("pick");
  expect(unmatched).toHaveBeenLastCalledWith("pick");
  leave();
  await tick();
  expect(changed).toHaveBeenLastCalledWith("PICK");
  expect(unmatched).toHaveBeenLastCalledWith("");
  expect(input().value).toBe("Pickers");
  expect(container.querySelector('[role="listbox"]')).toBeNull();
});

it("accepts a code typed in full when longer codes also match", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "QDX10", name: "Desk" }, { id: "QDX1", name: "Chair" }]);
  await render();
  type("qdx1");
  await tick();
  leave();
  expect(changed).toHaveBeenLastCalledWith("QDX1");
  expect(input().value).toBe("Chair");
});

it("keeps the line under the box until the mouse is released, so a click on Save lands", async () => {
  await render();
  act(() => input().focus());
  type("nothing");
  await tick();
  expect(container.textContent).toContain("No matches found.");
  act(() => { document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); });
  act(() => input().blur());
  expect(container.textContent).toContain("No matches found.");
  act(() => { document.body.dispatchEvent(new MouseEvent("mouseup", { bubbles: true })); });
  await tick();
  expect(container.textContent).not.toContain("No matches found.");
});

it("reports text that could mean several records instead of choosing one", async () => {
  vi.mocked(fetchLookup).mockResolvedValue([{ id: "A", name: "Pick A" }, { id: "B", name: "Pick B" }]);
  const unmatched = vi.fn();
  await render({ onUnmatched: unmatched });
  type("pick");
  await tick();
  leave();
  expect(changed).toHaveBeenLastCalledWith("");
  expect(unmatched).toHaveBeenLastCalledWith("pick");
  type("");
  expect(unmatched).toHaveBeenLastCalledWith("");
});
