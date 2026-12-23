import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../gui/src/lib/api", () => ({
  executePageButtonAction: vi.fn(),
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
  getPageConfig,
  loadFormData,
  type PageConfig,
} from "../../../gui/src/lib/api";
import { AppDialogs } from "../../../gui/src/components/core/AppDialogs";
import DynamicForm from "../../../gui/src/modules/DynamicForm";
(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const page = (form_structure: any[]): PageConfig => ({
  page: {
    id: 1,
    name: "edit_user",
    alias: "Edit user",
    type: "Form",
    folder_id: 1,
  },
  version: { id: 1, version: "test" },
  config: { form_structure, form_layout: { mode: "grid" } },
});

const render = async (config: PageConfig, values: Record<string, any> = {}) => {
  vi.mocked(getPageConfig).mockResolvedValue(config);
  vi.mocked(loadFormData).mockResolvedValue({ values, autocomplete_texts: {} });
  act(() =>
    root!.render(
      <>
        <DynamicForm
          pageName="edit_user"
          urlParams={new URLSearchParams("site=LDN")}
        />
        <AppDialogs />
      </>,
    ),
  );
  await act(async () => {
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
  });
};

beforeEach(() => {
  vi.mocked(executePageButtonAction).mockResolvedValue({ status: "ok" });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  vi.clearAllMocks();
});

describe("DynamicForm page options", () => {
  it("renders a password field that browsers do not autofill", async () => {
    await render(
      page([{ type: "password", name: "password", label: "Password" }]),
    );
    const input = container!.querySelector<HTMLInputElement>(
      'input[name="password"]',
    )!;
    expect(input.type).toBe("password");
    expect(input.getAttribute("autocomplete")).toBe("new-password");
    expect(input.value).toBe("");
  });

  it("sends a chosen file with the form and refuses one that is too large", async () => {
    await render(
      page([
        {
          type: "file",
          name: "sheet",
          label: "File",
          accept: ".csv",
          max_size_mb: 1,
        },
        {
          type: "button",
          id: "check",
          button_label: "Check",
          action: { type: "operation", operation: "data.check_file" },
        },
      ]),
    );
    const input =
      container!.querySelector<HTMLInputElement>('input[type="file"]')!;
    expect(input.accept).toBe(".csv");
    const choose = async (file: File) => {
      Object.defineProperty(input, "files", {
        configurable: true,
        value: [file],
      });
      await act(async () => {
        input.dispatchEvent(new Event("change", { bubbles: true }));
        await new Promise((resolve) => setTimeout(resolve, 30));
      });
    };
    await choose(new File([new Uint8Array(1024 * 1024 + 1)], "big.csv"));
    expect(container!.textContent).toContain("larger than 1 MB");
    await choose(new File(["a,b"], "small.csv"));
    expect(container!.textContent).not.toContain("larger than 1 MB");
    await act(async () =>
      container!.querySelector<HTMLButtonElement>("button")!.click(),
    );
    expect(vi.mocked(executePageButtonAction).mock.lastCall![2]).toEqual({
      form_data: {
        sheet: { name: "small.csv", size: 3, content: btoa("a,b") },
      },
    });
  });

  it("shows help text under a field", async () => {
    await render(
      page([
        {
          type: "text",
          name: "code",
          label: "Code",
          help: "Upper case, no spaces.",
        },
      ]),
    );
    expect(container!.querySelector("[data-field-help]")!.textContent).toBe(
      "Upper case, no spaces.",
    );
  });

  it("previews an image from another field and refuses unsafe URLs", async () => {
    const fields = [
      { type: "text", name: "logo_url", label: "Logo URL" },
      { type: "image", label: "Logo", source_field: "logo_url" },
    ];
    await render(page(fields), { logo_url: "https://cdn.example/logo.png" });
    expect(container!.querySelector("img")!.getAttribute("src")).toBe(
      "https://cdn.example/logo.png",
    );
    act(() => root!.unmount());
    root = createRoot(container!);
    await render(page(fields), { logo_url: "javascript:alert(1)" });
    expect(container!.querySelector("img")).toBeNull();
    expect(container!.textContent).toContain("No image");
  });

  it("fills form and parameter placeholders in the confirm message", async () => {
    await render(
      page([
        { type: "text", name: "email", label: "Email" },
        {
          type: "button",
          id: "reset",
          button_label: "Reset",
          action: {
            type: "sql",
            sql: "SELECT 1",
            confirm: "Reset {form.email} at {params.site}?",
          },
        },
      ]),
      { email: "a@b.c" },
    );
    const button = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent === "Reset",
    )!;
    await act(async () => button.click());
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain(
      "Reset a@b.c at LDN?",
    );
    expect(executePageButtonAction).not.toHaveBeenCalled();
  });

  it("opens a modal link over a standalone form instead of leaving it", async () => {
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      navigate: { page: "signals", params: {}, open_mode: "modal" },
    });
    const post = vi
      .spyOn(window, "postMessage")
      .mockImplementation(() => undefined);
    const hash = window.location.hash;
    await render(
      page([
        {
          type: "button",
          id: "signals",
          button_label: "Signals",
          action: { type: "navigate", on_success: {} },
        },
      ]),
    );
    const button = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent === "Signals",
    )!;
    await act(async () => button.click());
    expect(post).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "embedded:open_overlay",
        mode: "modal",
        page: "signals",
      }),
      "*",
    );
    expect(window.location.hash).toBe(hash);
    post.mockRestore();
  });
});
