import { describe, expect, it } from "vitest";

import {
  mapWorkbenchParams,
  resolveWorkbenchConfig,
} from "../../../gui/src/lib/workbenchConfig";

const config = {
  type: "workbench",
  parameters: {
    order_id: { type: "string", required: true },
  },
  workbench: {
    layout: { desktop: "columns", form_width: "wide" },
    validation: {
      source: "form_load",
      child: "form",
      field: "txt_order_id",
      matches_parent_parameter: "order_id",
      message: "Order is unavailable.",
    },
    form: {
      page: "add_orderline",
      title: "Add a Line",
      parameters: {
        order_id: { type: "url_param", value: "order_id" },
        mode: { type: "literal", value: "rapid" },
      },
    },
    table: {
      page: "order_lines",
      title: "Lines on this Order",
      parameters: {
        Order_ID: { type: "url_param", value: "order_id" },
      },
      show_actions: false,
    },
  },
};

describe("workbench config contract", () => {
  it("maps parent URL parameters and literals into each child contract", () => {
    const resolved = resolveWorkbenchConfig(
      config,
      new URLSearchParams("order_id=ORD-42"),
    );

    expect(resolved.ok).toBe(true);
    if (!resolved.ok) return;
    expect(resolved.formParams.toString()).toBe("order_id=ORD-42&mode=rapid");
    expect(resolved.tableParams.toString()).toBe("Order_ID=ORD-42");
    expect(resolved.config.layout).toEqual({
      desktop: "columns",
      form_width: "wide",
      section_style: "card",
      form_content_width: "contained",
      show_section_headers: true,
    });
    expect(resolved.config.table.show_actions).toBe(false);
    expect(resolved.validationExpectedValue).toBe("ORD-42");
  });

  it.each([
    ["stack", "rows"],
    ["split", "columns"],
  ] as const)(
    "normalizes the legacy %s desktop layout to %s",
    (legacyLayout, canonicalLayout) => {
      const legacy = structuredClone(config);
      legacy.workbench.layout.desktop = legacyLayout;

      const resolved = resolveWorkbenchConfig(
        legacy,
        new URLSearchParams("order_id=ORD-42"),
      );

      expect(resolved.ok).toBe(true);
      if (!resolved.ok) return;
      expect(resolved.config.layout.desktop).toBe(canonicalLayout);
    },
  );

  it("rejects unknown desktop layouts instead of silently changing them", () => {
    const malformed = structuredClone(config);
    malformed.workbench.layout.desktop = "floating";

    expect(
      resolveWorkbenchConfig(malformed, new URLSearchParams("order_id=ORD-42")),
    ).toEqual({
      ok: false,
      message: "Workbench desktop layout must be 'rows' or 'columns'.",
    });
  });

  it("supports flat full-width sections while rejecting unknown presentation values", () => {
    const flat = structuredClone(config);
    flat.workbench.layout.section_style = "flat";
    flat.workbench.layout.form_content_width = "full";
    flat.workbench.layout.show_section_headers = false;

    const resolved = resolveWorkbenchConfig(
      flat,
      new URLSearchParams("order_id=ORD-42"),
    );
    expect(resolved.ok).toBe(true);
    if (!resolved.ok) return;
    expect(resolved.config.layout.section_style).toBe("flat");
    expect(resolved.config.layout.form_content_width).toBe("full");
    expect(resolved.config.layout.show_section_headers).toBe(false);

    flat.workbench.layout.section_style = "floating";
    expect(
      resolveWorkbenchConfig(flat, new URLSearchParams("order_id=ORD-42")),
    ).toEqual({
      ok: false,
      message: "Workbench section style must be 'card' or 'flat'.",
    });
  });

  it("reports a useful error when a required parent parameter is missing", () => {
    const resolved = resolveWorkbenchConfig(config, new URLSearchParams());

    expect(resolved).toEqual({
      ok: false,
      message:
        "Missing required parameter: order_id. Open this workbench from its parent record.",
    });
  });

  it("rejects malformed child references and mappings before rendering", () => {
    const malformed = structuredClone(config);
    malformed.workbench.form.parameters.order_id.value = "missing_parent_param";

    const resolved = resolveWorkbenchConfig(
      malformed,
      new URLSearchParams("order_id=ORD-42"),
    );

    expect(resolved.ok).toBe(false);
    if (resolved.ok) return;
    expect(resolved.message).toContain(
      "references unknown parent parameter 'missing_parent_param'",
    );
  });

  it("requires a declarative parent validation probe", () => {
    const malformed = structuredClone(config);
    delete (malformed.workbench as any).validation;

    expect(
      resolveWorkbenchConfig(malformed, new URLSearchParams("order_id=ORD-42")),
    ).toEqual({
      ok: false,
      message: "Workbench must configure parent validation.",
    });
  });

  it("does not copy unrelated parent query state into either child", () => {
    const parent = new URLSearchParams(
      "order_id=ORD-42&page=9&filters=private",
    );
    expect(
      mapWorkbenchParams(
        {
          Order_ID: { type: "url_param", value: "order_id" },
        },
        parent,
      ).toString(),
    ).toBe("Order_ID=ORD-42");
  });
});
