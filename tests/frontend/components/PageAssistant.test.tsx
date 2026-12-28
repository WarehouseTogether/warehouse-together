import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import PageAssistant, {
  layoutSnapshot,
  renderCheck,
} from "../../../gui/src/components/PageAssistant";
import { http } from "../../../gui/src/lib/http";

vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({ showFlash: vi.fn() }),
}));
vi.mock("../../../gui/src/lib/dialogs", () => ({ confirmDialog: vi.fn() }));
vi.mock("../../../gui/src/lib/http", () => ({
  http: { post: vi.fn() },
  HttpError: Error,
}));

describe("AI page designer", () => {
  it("collects only pixel geometry", () => {
    const canvas = document.createElement("div");
    canvas.innerHTML =
      '<section data-widget-tile>Private customer</section><input value="private">';
    expect(layoutSnapshot(canvas)).toEqual([[0, 0, 0, 0, 0]]);
  });
  it("saves a checked draft before explicit promotion", async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const onPublished = vi.fn();
    const onPreview = vi.fn();
    const page = {
      page: {
        name: "stock",
        alias: "Stock",
        type: "widget",
        id: 1,
        folder_id: 1,
      },
      version: { id: 31, version: "a" },
      config: { widget: { sql: "SELECT 1" } },
    };
    const config = { widget: { sql: "SELECT 2" } };
    const post = vi.mocked(http.post);
    for (let n = 1; n <= 5; n++) {
      post.mockResolvedValueOnce({
        lookupResults: [{ name: "read_code", query: String(n) }],
        resources: ["read_code · " + n],
        finishLookups: false,
        run: { used: n * 1000, limit: 1000000 },
      });
    }
    post
      .mockResolvedValueOnce({
        config,
        model: "test",
        summary: "Changed",
        changes: [{ path: "sql", before: "SELECT 1", after: "SELECT 2" }],
      })
      .mockResolvedValueOnce({ config, draftId: 42, columns: ["value"] })
      .mockResolvedValueOnce({ summary: "Verified", changes: [] })
      .mockResolvedValueOnce({ status: "ok" });
    const button = (name: string) =>
      Array.from(document.querySelectorAll("button")).find(
        (b) => b.textContent === name,
      )!;
    const click = async (name: string) =>
      act(async () => {
        button(name).click();
        await new Promise((resolve) => setTimeout(resolve, 160));
      });
    try {
      await act(async () => {
        root.render(
          <PageAssistant
            page={page}
            onPreview={onPreview}
            onPublished={onPublished}
            onClose={vi.fn()}
          />,
        );
      });
      await act(async () => {
        const textarea = document.querySelector("textarea")!;
        Object.getOwnPropertyDescriptor(
          HTMLTextAreaElement.prototype,
          "value",
        )!.set!.call(textarea, "Change query");
        textarea.dispatchEvent(new Event("input", { bubbles: true }));
        expect(
          Array.from(
            document.querySelectorAll<HTMLInputElement>("input[type=checkbox]"),
          ).every((box) => box.checked),
        ).toBe(true);
      });
      await click("Generate draft");
      expect(post.mock.calls[0][1]).toMatchObject({
        action: "suggest",
        includeSql: true,
        prompt: "Change query",
        model: "gemini-3.1-flash-lite",
      });
      const runs = [0, 1, 5, 7].map(
        (i) => (post.mock.calls[i][1] as { runId: string }).runId,
      );
      expect(runs[0]).toMatch(/^[0-9a-f]{32}$/);
      expect(new Set(runs).size).toBe(1);
      expect(host.textContent).toContain(
        `${(5000).toLocaleString()} of ${(1000000).toLocaleString()} tokens used`,
      );
      expect(post.mock.calls[5][1]).toMatchObject({
        stepLookups: true,
        lookupResults: [{ name: "read_code", query: "5" }],
      });
      expect(onPreview).toHaveBeenLastCalledWith({
        ...page,
        config,
        previewDraftId: 42,
      });
      expect(post.mock.calls[6][1]).toMatchObject({
        action: "save_draft",
        config,
      });
      expect(post.mock.calls[7][1]).toMatchObject({
        compactLookups: true,
        lookupResults: [{ name: "read_code", query: "5" }],
        repairHistory: [expect.stringContaining("Draft #42 changed sql")],
        config,
        feedback: expect.stringContaining("Review the current draft"),
      });
      await click("Push to live");
      expect(post.mock.calls[8][1]).toMatchObject({
        action: "publish_draft",
        draftId: 42,
        version: 31,
        config,
      });
      expect(onPublished).toHaveBeenCalledOnce();
    } finally {
      await act(async () => root.unmount());
      host.remove();
      vi.unstubAllGlobals();
    }
  });
});

it("applies manual patches inline without contacting a model, then undoes the preview", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  const canvas = document.createElement("div");
  canvas.setAttribute("data-page-canvas", "");
  canvas.dataset.previewDraft = "43";
  document.body.append(canvas, host);
  const root = createRoot(host);
  const preview = vi.fn();
  const page = {
    page: {
      name: "demo",
      type: "dashboard",
      alias: "Demo",
      id: 1,
      folder_id: 1,
    },
    version: { id: 7, version: "v7" },
    config: { dashboard: { widgets: [] } },
  };
  const operations = [{ op: "add", path: "/header", value: { title: "Demo" } }];
  const config = { ...page.config, header: { title: "Demo" } };
  const post = vi.mocked(http.post);
  post.mockClear();
  post
    .mockResolvedValueOnce({
      config,
      summary: "Changed",
      model: "Manual",
      changes: operations,
    })
    .mockResolvedValueOnce({ config, draftId: 43 });
  const click = (title: string) =>
    act(async () => {
      Array.from(host.querySelectorAll("button"))
        .find((b) => b.textContent === title)!
        .click();
      await new Promise((resolve) => setTimeout(resolve, 160));
    });
  try {
    await act(async () =>
      root.render(
        <PageAssistant
          page={page}
          onPreview={preview}
          onPublished={vi.fn()}
          onClose={vi.fn()}
        />,
      ),
    );
    expect(host.querySelector("section")).toBeTruthy();
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    await click("Patch");
    await act(async () => {
      const editor = host.querySelector("textarea")!;
      Object.getOwnPropertyDescriptor(
        HTMLTextAreaElement.prototype,
        "value",
      )!.set!.call(editor, JSON.stringify(operations));
      editor.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await click("Save draft");
    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls[0][1]).toEqual({
      config: page.config,
      action: "patch",
      version: 7,
      operations,
    });
    expect(preview).toHaveBeenLastCalledWith({
      ...page,
      config,
      previewDraftId: 43,
    });
    expect(canvas.hasAttribute("inert")).toBe(true);
    await click("Undo");
    expect(preview).toHaveBeenLastCalledWith(null);
    expect(canvas.hasAttribute("inert")).toBe(false);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    canvas.remove();
    vi.unstubAllGlobals();
  }
});

it("passes the workbench error to the model and waits for each repaired draft", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div"),
    canvas = document.createElement("div");
  canvas.setAttribute("data-page-canvas", "");
  document.body.append(canvas, host);
  const root = createRoot(host);
  const page = {
    page: {
      name: "BOM_Workbench",
      type: "workbench",
      alias: "BOM",
      id: 2,
      folder_id: 1,
    },
    version: { id: 9, version: "v9" },
    config: { type: "workbench" },
  };
  const showError = (message: string) => {
    canvas.innerHTML = `<div role="alert" data-page-error="Workbench configuration"><p data-error-message>${message}</p><pre>Private details</pre></div>`;
  };
  showError("Unsupported mapping type");
  const post = vi.mocked(http.post).mockReset();
  const proposal = {
    config: { ...page.config, workbench: {} },
    changes: [{ path: "/workbench/form" }],
    summary: "Fixed",
    model: "test",
  };
  post
    .mockResolvedValueOnce(proposal)
    .mockResolvedValueOnce({ config: page.config, draftId: 10 })
    .mockResolvedValueOnce({
      ...proposal,
      config: { ...page.config, workbench: { parent: {} } },
    })
    .mockResolvedValueOnce({ config: page.config, draftId: 11 })
    .mockResolvedValueOnce({ changes: [], summary: "Verified" });
  const onPreview = (value: any) => {
    if (!value) return;
    canvas.dataset.previewDraft = String(value.previewDraftId);
    canvas.innerHTML = "<span data-page-loading></span>";
    setTimeout(() => {
      if (value.previewDraftId === 10)
        showError("Workbench must configure parent validation.");
      else
        canvas.innerHTML =
          '<div data-workbench="BOM_Workbench">Private row</div>';
    }, 130);
  };
  try {
    await act(async () =>
      root.render(
        <PageAssistant
          page={page}
          onPreview={onPreview}
          onClose={vi.fn()}
          onPublished={vi.fn()}
        />,
      ),
    );
    const input = host.querySelector("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLTextAreaElement.prototype,
        "value",
      )!.set!.call(input, "Fix this");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () =>
      Array.from(host.querySelectorAll("button"))
        .find((b) => b.textContent === "Generate draft")!
        .click(),
    );
    for (let i = 0; i < 12 && post.mock.calls.length < 5; i++)
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 110));
      });
    expect(post.mock.calls[0][1]).toMatchObject({
      renderCheck: {
        errors: [expect.stringContaining("Unsupported mapping type")],
      },
    });
    expect(post.mock.calls[2][1]).toMatchObject({
      feedback: expect.stringContaining(
        "Workbench must configure parent validation.",
      ),
      renderCheck: { hasAlert: true },
    });
    expect(post.mock.calls[4][1]).toMatchObject({
      renderCheck: { hasAlert: false, workbenchReady: true },
    });
    expect(JSON.stringify(post.mock.calls)).not.toContain("Private");
    expect(renderCheck(canvas).errors).toEqual([]);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    canvas.remove();
    vi.unstubAllGlobals();
  }
});
