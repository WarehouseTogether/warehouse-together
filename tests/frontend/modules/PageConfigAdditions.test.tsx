import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../gui/src/lib/api", () => ({
  executePageButtonAction: vi.fn(),
  fetchLookup: vi.fn(),
  fetchLookupOptions: vi.fn(),
  getPageConfig: vi.fn(),
  loadFormData: vi.fn(),
}));

const { showFlash } = vi.hoisted(() => ({ showFlash: vi.fn() }));

vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({ showFlash }),
}));

import {
  executePageButtonAction,
  fetchLookupOptions,
  getPageConfig,
  loadFormData,
  type PageConfig,
} from "../../../gui/src/lib/api";
import { AppDialogs } from "../../../gui/src/components/core/AppDialogs";
import { showActionMessage } from "../../../gui/src/lib/actionMessage";
import DynamicForm from "../../../gui/src/modules/DynamicForm";
import SqlEditor from "../../../gui/src/modules/editor/components/SqlEditor";
import SuccessDialogFields from "../../../gui/src/modules/editor/components/SuccessDialogFields";
import TableRowSource from "../../../gui/src/modules/editor/components/TableRowSource";
import { FIELD_PALETTE } from "../../../gui/src/modules/editor/types";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const page = (form_structure: any[]): PageConfig => ({
  page: {
    id: 1,
    name: "admin_page",
    alias: "Admin page",
    type: "NewForm",
    folder_id: 1,
  },
  version: { id: 1, version: "test" },
  config: { form_structure },
});

const saveButton = (on_success: Record<string, unknown> = {}) => ({
  type: "button",
  id: "save",
  name: "save",
  button_label: "Save",
  action: { type: "operation", operation: "keys.create", on_success },
});

const flushEffects = async () => {
  await act(async () => {
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
  });
};

const render = async (
  form_structure: any[],
  values: Record<string, unknown> = {},
) => {
  vi.mocked(getPageConfig).mockResolvedValue(page(form_structure));
  vi.mocked(loadFormData).mockResolvedValue({ values, autocomplete_texts: {} });
  act(() =>
    root?.render(
      <>
        <DynamicForm pageName="admin_page" />
        <AppDialogs />
      </>,
    ),
  );
  await flushEffects();
};

const clickButton = async (label: string) => {
  const button = Array.from(document.querySelectorAll("button")).find(
    (el) => el.textContent === label,
  );
  expect(button, `button ${label}`).toBeTruthy();
  await act(async () => {
    button!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await Promise.resolve();
  });
  await flushEffects();
};

const typeInto = (element: HTMLTextAreaElement, value: string) => {
  const setter = Object.getOwnPropertyDescriptor(
    HTMLTextAreaElement.prototype,
    "value",
  )?.set;
  act(() => {
    setter?.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

beforeEach(() => {
  vi.mocked(executePageButtonAction).mockResolvedValue({ status: "ok" });
  vi.mocked(fetchLookupOptions).mockResolvedValue({ options: [], count: 0 });
  (window as any).refreshAllDataTables = vi.fn();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  root = null;
  container = null;
  vi.clearAllMocks();
  delete (window as any).refreshAllDataTables;
});

describe("code field", () => {
  it("loads, edits and submits the value as plain text in a labelled monospace editor", async () => {
    const sql = "SELECT id, name\nFROM printers";
    await render(
      [
        {
          type: "code",
          name: "sql_query",
          label: "SQL query",
          language: "sql",
          rows: 14,
        },
        saveButton(),
      ],
      { sql_query: sql },
    );
    const editor = container!.querySelector("textarea") as HTMLTextAreaElement;
    expect(editor.value).toBe(sql);
    expect(editor.rows).toBe(14);
    expect(editor.className).toContain("font-mono");
    expect(editor.dataset.language).toBe("sql");
    expect(editor.getAttribute("aria-label")).toBeNull();
    const label = container!.querySelector(`label[for="${editor.id}"]`);
    expect(label?.textContent).toBe("SQL query");

    typeInto(editor, "SELECT 1\n-- changed");
    await clickButton("Save");
    expect(executePageButtonAction).toHaveBeenCalledWith(
      "admin_page",
      "save",
      { form_data: { sql_query: "SELECT 1\n-- changed" } },
      undefined,
    );
  });

  it("keeps the page editor's SQL editor unchanged by default", () => {
    act(() => root?.render(<SqlEditor value="" onChange={() => {}} />));
    const editor = container!.querySelector("textarea")!;
    expect(editor.getAttribute("aria-label")).toBe("SQL");
    expect(editor.className).toContain("h-56");
    expect(editor.placeholder).toContain("SELECT column1");
    act(() =>
      root?.render(
        <SqlEditor value="{}" language="json" rows={4} onChange={() => {}} />,
      ),
    );
    expect(
      container!.querySelector("textarea")!.getAttribute("aria-label"),
    ).toBe("JSON");
    expect(container!.querySelector("textarea")!.className).not.toContain(
      "h-56",
    );
  });

  it("is offered in the form designer palette", () => {
    expect(FIELD_PALETTE.map((item) => item.type)).toContain("code");
  });
});

describe("multi-select", () => {
  const roles = {
    type: "model_select",
    name: "roles",
    label: "Roles",
    lookup_source: "roles",
    multiple: true,
  };

  it("shows loaded array values as ticked options and submits an array", async () => {
    vi.mocked(fetchLookupOptions).mockResolvedValue({
      options: [
        { value: "admin", label: "Administrator" },
        { value: "picker", label: "Picker" },
        { value: "packer", label: "Packer" },
      ],
      count: 3,
    });
    await render([roles, saveButton()], { roles: ["admin", "retired_role"] });
    const boxes = Array.from(
      container!.querySelectorAll<HTMLInputElement>(
        '[data-multi-select] input[type="checkbox"]',
      ),
    );
    expect(boxes.map((box) => box.parentElement!.textContent)).toEqual([
      "Administrator",
      "Picker",
      "Packer",
      "retired_role",
    ]);
    expect(boxes.map((box) => box.checked)).toEqual([true, false, false, true]);
    // No searchable single-value input replaces the list.
    expect(container!.querySelector('[role="combobox"]')).toBeNull();
    expect(container!.querySelector("legend")?.textContent).toBe("Roles");

    act(() => boxes[1].click());
    act(() => boxes[0].click());
    await clickButton("Save");
    expect(executePageButtonAction).toHaveBeenCalledWith(
      "admin_page",
      "save",
      { form_data: { roles: ["retired_role", "picker"] } },
      undefined,
    );
  });

  it("supports plain select options and blocks an empty required list", async () => {
    await render(
      [
        {
          type: "select",
          name: "scopes",
          label: "Scopes",
          multiple: true,
          required: true,
          options: [
            { value: "read", label: "Read" },
            { value: "write", label: "Write" },
          ],
        },
        saveButton(),
      ],
      { scopes: [] },
    );
    await clickButton("Save");
    expect(executePageButtonAction).not.toHaveBeenCalled();
    expect(container!.textContent).toContain("Scopes is required.");
    const read = container!.querySelector<HTMLInputElement>(
      "[data-multi-select] input",
    )!;
    act(() => read.click());
    await clickButton("Save");
    expect(executePageButtonAction).toHaveBeenCalledWith(
      "admin_page",
      "save",
      { form_data: { scopes: ["read"] } },
      undefined,
    );
  });
});

describe("action messages", () => {
  it("shows a dialog with the server-filled message, copies the named value and waits before refreshing", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const log = vi.spyOn(console, "log");
    const hashBefore = window.location.hash;
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      message: "Key created: wt_secret_123",
      message_mode: "dialog",
      copy_text: "wt_secret_123",
      refresh: "page",
      result: { raw_key: "wt_secret_123" },
    });
    await render([
      saveButton({
        message: "Key created: {result.raw_key}",
        message_mode: "dialog",
        copy: "{result.raw_key}",
      }),
    ]);
    await clickButton("Save");

    const dialog = document.querySelector('[role="dialog"]')!;
    expect(dialog.textContent).toContain("Key created: wt_secret_123");
    expect(showFlash).not.toHaveBeenCalled();
    expect((window as any).refreshAllDataTables).not.toHaveBeenCalled();

    await clickButton("Copy");
    expect(writeText).toHaveBeenCalledWith("wt_secret_123");
    expect(document.body.textContent).toContain("Copied");

    await clickButton("Close");
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect((window as any).refreshAllDataTables).toHaveBeenCalledOnce();
    expect(loadFormData).toHaveBeenCalledTimes(2);

    expect(setItem.mock.calls.flat().join(" ")).not.toContain("wt_secret_123");
    expect(log.mock.calls.flat().join(" ")).not.toContain("wt_secret_123");
    expect(window.location.hash).toBe(hashBefore);
  });

  it("still uses a toast for ordinary messages", async () => {
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      message: "Printer saved",
    });
    await render([saveButton({ message: "Printer saved" })]);
    await clickButton("Save");
    expect(showFlash).toHaveBeenCalledWith("Printer saved");
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  });

  it("copies the whole message when no copy value is configured", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    act(() => root?.render(<AppDialogs />));
    let done!: Promise<void>;
    await act(async () => {
      done = showActionMessage(
        { message: "Token: abc", message_mode: "dialog" },
        showFlash,
        { title: "Create" },
      );
    });
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain(
      "Create",
    );
    await clickButton("Copy");
    expect(writeText).toHaveBeenCalledWith("Token: abc");
    await clickButton("Close");
    await done;
    await showActionMessage({}, showFlash, { fallback: "Action completed" });
    expect(showFlash).toHaveBeenCalledWith("Action completed");
  });
});

describe("page editor controls", () => {
  it("edits the dialog options of a button", () => {
    const onChange = vi.fn();
    act(() =>
      root?.render(
        <SuccessDialogFields
          id="d"
          success={{ message: "x" }}
          onChange={onChange}
        />,
      ),
    );
    act(() => container!.querySelector<HTMLInputElement>("#d")!.click());
    expect(onChange).toHaveBeenCalledWith({ message_mode: "dialog" });
    act(() =>
      root?.render(
        <SuccessDialogFields
          id="d"
          success={{ message: "x", message_mode: "dialog", copy: "{result.k}" }}
          onChange={onChange}
        />,
      ),
    );
    expect(container!.querySelector<HTMLInputElement>("#d_copy")!.value).toBe(
      "{result.k}",
    );
    act(() => container!.querySelector<HTMLInputElement>("#d")!.click());
    expect(onChange).toHaveBeenLastCalledWith({
      message_mode: undefined,
      copy: undefined,
    });
  });

  it("switches a table between SQL and a page operation", () => {
    const onChange = vi.fn();
    act(() => root?.render(<TableRowSource onChange={onChange} />));
    const select =
      container!.querySelector<HTMLSelectElement>("#table_row_source")!;
    expect(select.value).toBe("sql");
    act(() => {
      select.value = "operation";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith({ type: "operation", operation: "" });
    act(() =>
      root?.render(
        <TableRowSource
          source={{ type: "operation", operation: "logs.list" }}
          onChange={onChange}
        />,
      ),
    );
    expect(
      container!.querySelector<HTMLInputElement>("#table_row_source_operation")!
        .value,
    ).toBe("logs.list");
    act(() => {
      const next =
        container!.querySelector<HTMLSelectElement>("#table_row_source")!;
      next.value = "sql";
      next.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(onChange).toHaveBeenLastCalledWith(undefined);
  });
});
