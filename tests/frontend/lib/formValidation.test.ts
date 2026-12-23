import { describe, expect, it } from "vitest";

import {
  localDateInputValue,
  resolveConfiguredDateBoundary,
  validateConfiguredForm,
} from "../../../gui/src/lib/formValidation";

describe("validateConfiguredForm", () => {
  it("blocks required values before an action request", () => {
    const errors = validateConfiguredForm(
      [
        {
          name: "order_id",
          label: "Order Number",
          required: true,
          type: "text",
        },
        {
          name: "client_id",
          label: "Owning Client",
          required: true,
          type: "model_select",
        },
        { name: "save", type: "button" },
      ],
      { order_id: "   " },
    );

    expect(errors).toEqual({
      order_id: "Order Number is required.",
      client_id: "Owning Client is required.",
    });
  });

  it("applies configured length, pattern, and number constraints", () => {
    expect(
      validateConfiguredForm(
        [
          {
            name: "order_id",
            label: "Order Number",
            minlength: 3,
            pattern: "^[A-Z0-9-]+$",
            type: "text",
          },
          {
            name: "quantity",
            label: "Quantity",
            min: 1,
            max: 10,
            type: "number",
          },
        ],
        { order_id: "a", quantity: 0 },
      ),
    ).toEqual({
      order_id: "Order Number must be at least 3 characters long.",
      quantity: "Quantity must be at least 1.",
    });
  });

  it("resolves a local today boundary and rejects past dates with a business message", () => {
    const now = new Date(2026, 7, 9, 12, 0, 0);

    expect(localDateInputValue(now)).toBe("2026-08-09");
    expect(resolveConfiguredDateBoundary("today", now)).toBe("2026-08-09");
    expect(
      validateConfiguredForm(
        [{ name: "ship_by", label: "Ship By", min: "today", type: "date" }],
        { ship_by: "2026-08-08" },
        now,
      ),
    ).toEqual({ ship_by: "Ship By cannot be before today." });
    expect(
      validateConfiguredForm(
        [{ name: "ship_by", label: "Ship By", min: "today", type: "date" }],
        { ship_by: "2026-08-09" },
        now,
      ),
    ).toEqual({});
  });
});

// The server runs the same cases: neither implementation can drift silently.
import sharedCases from '../../fixtures/page_system/form_validation.json';

describe('shared server/browser validation contract', () => {
  for (const testCase of sharedCases) {
    it(testCase.name, () => {
      expect(validateConfiguredForm(testCase.structure, testCase.values, new Date(2026, 8, 6, 12))).toEqual(testCase.errors);
    });
  }
});
