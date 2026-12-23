import { describe, expect, it } from "vitest";

import {
  resolveFormElementLayout,
  resolveFormLayout,
} from "../../../gui/src/lib/formLayout";

describe("form layout normalization", () => {
  it("uses the grid renderer with default settings", () => {
    expect(resolveFormLayout(undefined)).toMatchObject({
      columns: { md: 2, xl: 2 },
      labelPosition: "top",
    });
    expect(resolveFormLayout(undefined).className).toContain("grid grid-cols-1");
  });

  it("normalizes responsive columns and preserves a one-column mobile base", () => {
    const layout = resolveFormLayout({
      mode: "grid",
      columns: { md: 3, xl: 99 },
      gap: "compact",
      label_position: "side",
    });

    expect(layout).toMatchObject({
      columns: { md: 3, xl: 6 },
      gap: "compact",
      labelPosition: "side",
    });
    expect(layout.className).toContain("grid-cols-1");
    expect(layout.className).toContain("md:grid-cols-3");
    expect(layout.className).toContain("xl:grid-cols-6");
  });

  it("clamps explicit spans and starts so elements cannot overflow the configured grid", () => {
    const layout = resolveFormLayout({
      mode: "grid",
      columns: { md: 3, xl: 4 },
    });
    const placement = resolveFormElementLayout(
      {
        md: { span: 2, start: 3 },
        xl: { span: 99, start: 4 },
      },
      layout,
    );

    expect(placement).toMatchObject({
      mdSpan: 2,
      mdStart: 2,
      xlSpan: 4,
      xlStart: 1,
    });
    expect(placement.className).toContain("md:col-span-2");
    expect(placement.className).toContain("md:col-start-2");
    expect(placement.className).toContain("xl:col-span-4");
  });

  it("makes structural elements full width by default but allows an explicit override", () => {
    const layout = resolveFormLayout({
      mode: "grid",
      columns: { md: 2, xl: 3 },
    });

    expect(
      resolveFormElementLayout(undefined, layout, true).className,
    ).toContain("md:col-span-full");
    expect(
      resolveFormElementLayout({ xl: { span: 1 } }, layout, true),
    ).toMatchObject({
      mdSpan: "full",
      xlSpan: 1,
    });
  });
});
