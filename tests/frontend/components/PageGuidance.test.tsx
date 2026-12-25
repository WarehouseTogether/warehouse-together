import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import { PageGuidance } from "../../../gui/src/components/core/PageGuidance";
import { PageGuidancePreferencesProvider } from "../../../gui/src/providers/PageGuidancePreferences";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

describe("configured page guidance", () => {
  it("shows instructions as plain text and leaves no empty block for blank or malformed guidance", () => {
    localStorage.setItem("wms:page-descriptions:1", "shown");
    const container = document.createElement("div");
    const root = createRoot(container);
    act(() =>
      root.render(
        <PageGuidancePreferencesProvider userId={1}>
          <PageGuidance
            config={{
              header: {
                header_text:
                  "  Scan the item.\nThen confirm its quantity. <script>untrusted()</script>  ",
              },
            }}
          />
        </PageGuidancePreferencesProvider>,
      ),
    );
    expect(container.textContent).toBe(
      "Scan the item.\nThen confirm its quantity. <script>untrusted()</script>",
    );
    expect(container.querySelector("script")).toBeNull();
    for (const value of ["", " ", null, undefined, {}]) {
      act(() =>
        root.render(
          <PageGuidancePreferencesProvider userId={1}>
            <PageGuidance config={{ header: { header_text: value } }} />
          </PageGuidancePreferencesProvider>,
        ),
      );
      expect(container.innerHTML).toBe("");
    }
    act(() => root.unmount());
    localStorage.clear();
  });
});
