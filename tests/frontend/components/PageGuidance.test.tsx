import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import { PageGuidance } from "../../../gui/src/components/core/PageGuidance";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

describe("configured page guidance", () => {
  it("shows instructions as plain text and leaves no empty block for blank or malformed guidance", () => {
    const container = document.createElement("div");
    const root = createRoot(container);
    act(() =>
      root.render(
        <PageGuidance
          config={{
            header: {
              header_text:
                "  Scan the item.\nThen confirm its quantity. <script>untrusted()</script>  ",
            },
          }}
        />,
      ),
    );
    expect(container.textContent).toBe(
      "Scan the item.\nThen confirm its quantity. <script>untrusted()</script>",
    );
    expect(container.querySelector("script")).toBeNull();
    for (const value of ["", " ", null, undefined, {}]) {
      act(() =>
        root.render(
          <PageGuidance config={{ header: { header_text: value } }} />,
        ),
      );
      expect(container.innerHTML).toBe("");
    }
    act(() => root.unmount());
  });
});
