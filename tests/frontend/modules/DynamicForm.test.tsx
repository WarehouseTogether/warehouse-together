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

const { closeAllOverlays, showFlash } = vi.hoisted(() => ({
  closeAllOverlays: vi.fn(),
  showFlash: vi.fn(),
}));

vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({ closeAllOverlays, showFlash }),
}));

import {
  executePageButtonAction,
  fetchLookup,
  fetchLookupOptions,
  getPageConfig,
  loadFormData,
  type PageConfig,
} from "../../../gui/src/lib/api";
import { AppDialogs } from "../../../gui/src/components/core/AppDialogs";
import DynamicForm from "../../../gui/src/modules/DynamicForm";

(
  globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const pageConfig: PageConfig = {
  page: {
    id: 75,
    name: "create_order",
    alias: "Create Order",
    type: "NewForm",
    folder_id: 8,
  },
  version: { id: 1, version: "test" },
  config: {
    form_structure: [
      {
        label: "Ship By",
        min: "today",
        name: "txt_ship_by_date",
        required: true,
        type: "date",
      },
      {
        action: { type: "sql", sql: "SELECT 1" },
        button_label: "Create Order",
        id: "create",
        name: "create",
        type: "button",
      },
    ],
  },
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flushEffects = async () => {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
};

const changeInput = (input: HTMLInputElement, value: string) => {
  const valueSetter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  )?.set;
  act(() => {
    valueSetter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 7, 9, 12, 0, 0));
  vi.mocked(getPageConfig).mockResolvedValue(pageConfig);
  vi.mocked(loadFormData).mockResolvedValue({
    values: {},
    autocomplete_texts: {},
  });
  vi.mocked(executePageButtonAction).mockResolvedValue({ status: "ok" });
  vi.mocked(fetchLookup).mockResolvedValue([]);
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
  vi.useRealTimers();
});

describe("DynamicForm date action boundary", () => {
  it("applies configured defaults when form load data has no value", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_structure = [
      {
        type: "select",
        name: "shipment_type",
        label: "Type",
        defaultValue: "ORDER",
        options: [
          { value: "ORDER", label: "Order" },
          { value: "TRANSFER", label: "Transfer" },
        ],
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);

    act(() => {
      root?.render(<DynamicForm pageName="add_outbound_shipment" />);
    });
    await flushEffects();

    expect(
      (container?.querySelector("select") as HTMLSelectElement).value,
    ).toBe("ORDER");
  });

  it("refreshes visible tables after a successful standalone form action", async () => {
    act(() => {
      root?.render(<DynamicForm pageName="create_order" />);
    });
    await flushEffects();

    const dateInput = container?.querySelector(
      'input[type="date"]',
    ) as HTMLInputElement;
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Create Order"),
    );
    changeInput(dateInput, "2026-08-09");
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    expect((window as any).refreshAllDataTables).toHaveBeenCalledOnce();
    expect(showFlash).toHaveBeenCalledWith("Saved");
    expect(container?.textContent).not.toContain("Saved");
  });

  it("closes its pop-up before opening the next page", async () => {
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      navigate: { page: "manage_order", params: { order_id: "SO-1" } },
    });
    act(() => {
      root?.render(
        <div data-overlay-id="overlay-1" data-overlay-mode="modal">
          <DynamicForm pageName="create_order" />
        </div>,
      );
    });
    await flushEffects();

    changeInput(
      container?.querySelector('input[type="date"]') as HTMLInputElement,
      "2026-08-09",
    );
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Create Order"),
    );
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });
    await flushEffects();

    expect(closeAllOverlays).toHaveBeenCalledOnce();
    expect(window.location.hash).toContain("#/pages/manage_order?order_id=SO-1");
    window.location.hash = "";
  });

  it("reloads shipped status after a standalone close-and-refresh action", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_structure = [
      { type: "text", name: "status", label: "Status", readOnly: true },
      {
        type: "button",
        name: "ship",
        id: "ship",
        button_label: "Confirm Ship",
        action: {
          type: "request",
          request: { method: "POST", url: "/api/outbound-shipments/S/ship" },
        },
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    vi.mocked(loadFormData)
      .mockResolvedValueOnce({
        values: { status: "OPEN" },
        autocomplete_texts: {},
      })
      .mockResolvedValue({
        values: { status: "SHIPPED" },
        autocomplete_texts: {},
      });
    vi.mocked(executePageButtonAction).mockResolvedValue({
      status: "ok",
      refresh: "close_and_refresh",
    });
    act(() => root?.render(<DynamicForm pageName="ship_outbound_shipment" />));
    await flushEffects();
    expect((container?.querySelector("input") as HTMLInputElement).value).toBe(
      "OPEN",
    );
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Confirm Ship"),
    );
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });
    await flushEffects();
    expect((container?.querySelector("input") as HTMLInputElement).value).toBe(
      "SHIPPED",
    );
    expect(loadFormData).toHaveBeenCalledTimes(2);
  });

  it("submits the latest native datetime input value", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_structure = [
      { type: "datetime", name: "planned_start_at", label: "Planned start" },
      {
        type: "button",
        name: "save",
        id: "save",
        button_label: "Save changes",
        action: { type: "sql", sql: "SELECT 1" },
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);

    act(() => {
      root?.render(<DynamicForm pageName="edit_inbound_shipment" />);
    });
    await flushEffects();

    const datetimeInput = container?.querySelector(
      'input[type="datetime-local"]',
    ) as HTMLInputElement;
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Save changes"),
    );

    changeInput(datetimeInput, "2026-08-22T09:15");
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    expect(executePageButtonAction).toHaveBeenCalledWith(
      "edit_inbound_shipment",
      "save",
      { form_data: { planned_start_at: "2026-08-22T09:15" } },
      undefined,
    );
  });

  it("renders today as the native minimum and blocks a past date before the action request", async () => {
    act(() => {
      root?.render(<DynamicForm pageName="create_order" />);
    });
    await flushEffects();

    const dateInput = container?.querySelector(
      'input[type="date"]',
    ) as HTMLInputElement | null;
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Create Order"),
    );

    expect(dateInput?.min).toBe("2026-08-09");
    expect(dateInput?.getAttribute("aria-required")).toBe("true");
    const dateLabel = Array.from(
      container?.querySelectorAll("label") || [],
    ).find((label) => label.textContent?.includes("Ship By"));
    expect(dateLabel?.htmlFor).toBe(dateInput?.id);
    expect(submit).toBeTruthy();

    changeInput(dateInput as HTMLInputElement, "2026-08-08");
    act(() =>
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );

    expect(container?.textContent).toContain("Ship By cannot be before today.");
    expect(dateInput?.getAttribute("aria-invalid")).toBe("true");
    const describedBy = dateInput?.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy || "")?.textContent).toContain(
      "Ship By cannot be before today.",
    );
    expect(executePageButtonAction).not.toHaveBeenCalled();

    changeInput(dateInput as HTMLInputElement, "2026-08-09");
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    expect(executePageButtonAction).toHaveBeenCalledOnce();
  });

  it("notifies a compositor only after a successful action response", async () => {
    window.location.hash = "#/pages/create_order";
    vi.mocked(executePageButtonAction).mockResolvedValue({
      navigate: { page: "order_lines", params: { Order_ID: "ORD-42" } },
      redirect_url: "/ui/order_lines?Order_ID=ORD-42",
      refresh: "close_and_refresh",
      status: "ok",
    });
    const onActionSuccess = vi.fn(() => true);
    act(() => {
      root?.render(
        <DynamicForm
          pageName="create_order"
          onActionSuccess={onActionSuccess}
        />,
      );
    });
    await flushEffects();

    const dateInput = container?.querySelector(
      'input[type="date"]',
    ) as HTMLInputElement;
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Create Order"),
    );
    changeInput(dateInput, "2026-08-09");
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    expect(onActionSuccess).toHaveBeenCalledOnce();
    expect(window.location.hash).toBe("#/pages/create_order");
  });

  it("shows action errors as a global flash without notifying a compositor", async () => {
    vi.mocked(executePageButtonAction).mockResolvedValue({
      error: "Order processing has already started.",
    });
    const onActionSuccess = vi.fn(() => true);
    act(() => {
      root?.render(
        <DynamicForm
          pageName="create_order"
          onActionSuccess={onActionSuccess}
        />,
      );
    });
    await flushEffects();

    const dateInput = container?.querySelector(
      'input[type="date"]',
    ) as HTMLInputElement;
    const submit = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Create Order"),
    );
    changeInput(dateInput, "2026-08-09");
    await act(async () => {
      submit?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    expect(onActionSuccess).not.toHaveBeenCalled();
    expect(showFlash).toHaveBeenCalledWith(
      "Order processing has already started.",
      "error",
    );
    expect(container?.textContent).not.toContain(
      "Order processing has already started.",
    );
  });
});

describe("DynamicForm responsive layout", () => {
  it("renders all forms with the responsive grid", async () => {
    act(() => {
      root?.render(<DynamicForm pageName="create_order" />);
    });
    await flushEffects();

    const form = container?.querySelector("form");
    expect(form?.dataset.formLayout).toBe("grid");
    expect(form?.className).toContain("grid-cols-1");
    expect(form?.className).toContain("md:grid-cols-2");
  });

  it("renders a configured grid inside a stacked-label workbench form", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_layout = {
      mode: "grid",
      columns: { md: 2, xl: 3 },
      gap: "compact",
      label_position: "side",
    };
    configured.config.form_structure = [
      {
        type: "text",
        name: "product_id",
        label: "Product",
        layout: { md: { span: 2 }, xl: { span: 2, start: 2 } },
      },
      {
        type: "text",
        name: "quantity",
        label: "Quantity",
      },
      {
        type: "button",
        name: "save",
        id: "save",
        button_label: "Save",
        action: { type: "sql", sql: "SELECT 1" },
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);

    act(() => {
      root?.render(
        <DynamicForm pageName="create_order" fieldLayout="stacked" />,
      );
    });
    await flushEffects();

    const form = container?.querySelector("form");
    const product = Array.from(container?.querySelectorAll("label") || []).find(
      (label) => label.textContent?.trim() === "Product",
    )?.parentElement;
    const button = Array.from(container?.querySelectorAll("button") || []).find(
      (button) => button.textContent?.includes("Save"),
    )?.parentElement;

    expect(form?.dataset.formLayout).toBe("grid");
    expect(form?.dataset.columnsMd).toBe("2");
    expect(form?.className).toContain("grid-cols-1");
    expect(form?.className).toContain("md:grid-cols-2");
    expect(form?.className).toContain("xl:grid-cols-3");
    expect(product?.dataset.layoutSpanMd).toBe("2");
    expect(product?.dataset.layoutStartXl).toBe("2");
    expect(product?.className).toContain("md:col-span-2");
    expect(product?.querySelector("label")?.className).not.toContain(
      "sm:pt-1.5",
    );
    expect(button?.dataset.layoutSpanMd).toBe("full");
  });

  it("keeps neighboring controls top-aligned when validation text makes one field taller", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_layout = {
      mode: "grid",
      columns: { md: 3, xl: 3 },
      gap: "normal",
      label_position: "top",
    };
    configured.config.form_structure = [
      {
        type: "text",
        name: "return_id",
        label: "RMA Number",
        readOnly: true,
      },
      {
        type: "text",
        name: "product_id",
        label: "Product",
        required: true,
      },
      {
        type: "number",
        name: "quantity",
        label: "Expected Quantity",
        required: true,
      },
      {
        type: "button",
        name: "save",
        id: "save",
        button_label: "Add Line",
        action: { type: "sql", sql: "SELECT 1" },
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    vi.mocked(loadFormData).mockResolvedValue({
      values: { return_id: "RMA000001" },
      autocomplete_texts: {},
    });

    act(() => {
      root?.render(<DynamicForm pageName="add_return_line" />);
    });
    await flushEffects();

    const button = Array.from(container?.querySelectorAll("button") || []).find(
      (candidate) => candidate.textContent?.trim() === "Add Line",
    );
    expect(button?.parentElement?.className).toContain("pt-1");
    expect(button?.parentElement?.className).not.toContain("-mt-4");

    act(() => {
      button?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    const fieldFor = (labelText: string) =>
      Array.from(container?.querySelectorAll("label") || []).find(
        (label) => label.textContent?.trim() === labelText,
      )?.parentElement;
    const rmaField = fieldFor("RMA Number");
    const productField = fieldFor("Product *");

    expect(rmaField?.className).toContain("h-fit");
    expect(productField?.className).toContain("h-fit");
    expect(productField?.textContent).toContain("Product is required.");
    expect(rmaField?.querySelector('[id$="-error"]')).toBeNull();
    expect(button?.parentElement?.className).toContain("-mt-4 md:-mt-5");
  });
});

describe("DynamicForm accessibility", () => {
  it("associates visible labels and descriptions with every supported form control", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_structure = [
      { type: "header", name: "details_header", label: "Line details" },
      {
        type: "alert",
        name: "instructions",
        text: "Scan or enter the product details.",
        alertType: "info",
      },
      {
        type: "text",
        name: "product_code",
        label: "Product code",
        minlength: 2,
      },
      { type: "number", name: "quantity", label: "Quantity" },
      { type: "date", name: "ship_date", label: "Ship date" },
      { type: "datetime", name: "appointment", label: "Appointment" },
      { type: "textarea", name: "notes", label: "Notes" },
      {
        type: "select",
        name: "priority",
        label: "Priority",
        options: [{ value: "normal", label: "Normal" }],
      },
      {
        type: "model_select",
        name: "owner_id",
        label: "Owner",
        lookup_source: "owners",
      },
      { type: "checkbox", name: "active", label: "Active" },
      {
        type: "radio",
        name: "handling",
        label: "Handling",
        options: [
          { value: "standard", label: "Standard" },
          { value: "fragile", label: "Fragile" },
        ],
      },
      {
        type: "autocomplete",
        name: "location_id",
        label: "Location",
        lookup_source: "locations",
      },
      { type: "guid", name: "line_guid", label: "Line GUID" },
      { type: "autogen_id", name: "line_id", label: "Line ID" },
      {
        type: "button",
        name: "save",
        id: "save",
        button_label: "Save line",
        action: { type: "sql", sql: "SELECT 1" },
      },
    ];
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    vi.mocked(fetchLookupOptions).mockResolvedValue({
      options: [{ value: "DEFAULT", label: "Default owner" }],
      count: 1,
    });

    act(() => {
      root?.render(<DynamicForm pageName="create_order" />);
    });
    await flushEffects();

    const labelledControl = (labelText: string) => {
      const label = Array.from(container?.querySelectorAll("label") || []).find(
        (candidate) => candidate.textContent?.trim() === labelText,
      );
      expect(
        label?.htmlFor,
        `${labelText} should target a control`,
      ).toBeTruthy();
      const control = document.getElementById(label?.htmlFor || "");
      expect(control, `${labelText} control should exist`).toBeTruthy();
      return control as HTMLElement;
    };

    [
      "Product code",
      "Quantity",
      "Ship date",
      "Appointment",
      "Notes",
      "Priority",
      "Owner",
      "Active",
      "Location",
      "Line GUID",
      "Line ID",
    ].forEach(labelledControl);

    const owner = labelledControl("Owner");
    expect(owner.getAttribute("role") || owner.tagName.toLowerCase()).toBe(
      "combobox",
    );
    const location = labelledControl("Location");
    expect(location.getAttribute("role")).toBe("combobox");
    expect(location.getAttribute("aria-expanded")).toBe("false");

    const product = labelledControl("Product code");
    const productDescriptionId = product.getAttribute("aria-describedby");
    expect(productDescriptionId).toBeTruthy();
    expect(
      document.getElementById(productDescriptionId || "")?.textContent,
    ).toContain("Min length: 2");

    const radioFieldset = Array.from(
      container?.querySelectorAll("fieldset") || [],
    ).find(
      (fieldset) =>
        fieldset.querySelector("legend")?.textContent === "Handling",
    );
    expect(radioFieldset).toBeTruthy();
    ["Standard", "Fragile"].forEach((optionLabel) => {
      const label = Array.from(
        radioFieldset?.querySelectorAll("label") || [],
      ).find((candidate) => candidate.textContent?.trim() === optionLabel);
      expect(
        document.getElementById(label?.htmlFor || "")?.getAttribute("type"),
      ).toBe("radio");
    });

    expect(container?.querySelector("h3")?.textContent).toBe("Line details");
    expect(container?.querySelector('[role="status"]')?.textContent).toContain(
      "Scan or enter the product details.",
    );
    expect(
      container?.querySelector(
        'button[aria-label="Generate GUID for Line GUID"]',
      ),
    ).toBeTruthy();
    expect(
      Array.from(container?.querySelectorAll("button") || []).some(
        (button) => button.textContent?.trim() === "Save line",
      ),
    ).toBe(true);
  });

  it("generates collision-safe control ids when the same page form is rendered twice", async () => {
    act(() => {
      root?.render(
        <>
          <DynamicForm pageName="create_order" />
          <DynamicForm pageName="create_order" />
        </>,
      );
    });
    await flushEffects();

    const dateInputs = Array.from(
      container?.querySelectorAll('input[type="date"]') || [],
    ) as HTMLInputElement[];
    expect(dateInputs).toHaveLength(2);
    expect(dateInputs[0].id).not.toBe(dateInputs[1].id);
    dateInputs.forEach((input) => {
      expect(container?.querySelector(`label[for="${input.id}"]`)).toBeTruthy();
    });
  });
});

it("keeps optional single-option fields blank and allows clearing a profile", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  configured.config.form_structure = [
    {
      type: "model_select",
      name: "profile",
      label: "Optional profile",
      lookup_source: "inspection_profiles",
    },
    {
      type: "model_select",
      name: "required_profile",
      label: "Required profile",
      lookup_source: "inspection_profiles",
      required: true,
    },
    {
      type: "select",
      name: "type",
      label: "Optional type",
      options: [{ value: "ONLY", label: "Only" }],
    },
    {
      type: "autocomplete",
      name: "destination",
      label: "Optional destination",
      lookup_source: "locations",
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [{ value: "ONLY", label: "Only" }],
    count: 1,
  });
  vi.mocked(fetchLookup).mockResolvedValue([
    { id: "ONLY", name: "Only" },
  ]);
  act(() => root?.render(<DynamicForm pageName="inspection_type_edit" />));
  await flushEffects();
  const profile = container!.querySelector(
    'input[name="profile"]',
  ) as HTMLInputElement;
  expect(profile.value).toBe("");
  expect(
    (
      container!.querySelector(
        'input[name="required_profile"]',
      ) as HTMLSelectElement
    ).value,
  ).toBe("Only");
  expect(
    (container!.querySelector('select[name="type"]') as HTMLSelectElement)
      .value,
  ).toBe("");
  changeInput(profile, "Only");
  changeInput(profile, "");
  await flushEffects();
  expect(profile.value).toBe("");
  const destination = container!.querySelector(
    'input[name="destination"]',
  ) as HTMLInputElement;
  expect(destination.value).toBe("");
  changeInput(destination, "Only");
  changeInput(destination, "");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(250);
  });
  expect(destination.value).toBe("");
});

it("reacts to conditions, preserves hidden input, and blocks disabled actions", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  const enabled = { source: "form", field: "locked", op: "eq", value: true };
  configured.config.form_structure = [
    { type: "checkbox", name: "locked", label: "Locked", defaultValue: false },
    {
      type: "text",
      name: "reason",
      label: "Reason",
      visible_when: enabled,
      required_when: enabled,
    },
    {
      type: "text",
      name: "reference",
      label: "Reference",
      disabled_when: enabled,
    },
    {
      type: "button",
      id: "save",
      button_label: "Save",
      disabled_when: { not: enabled },
      disabled_reason: "Select a lock",
      action: { type: "sql", sql: "SELECT 1" },
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  act(() => root?.render(<DynamicForm pageName="test" />));
  await flushEffects();
  const save = () => container!.querySelector("button") as HTMLButtonElement;
  expect(save().disabled).toBe(true);
  expect(container!.querySelector('[name="reason"]')).toBeNull();
  const checkbox = container!.querySelector(
    'input[type="checkbox"]',
  ) as HTMLInputElement;
  act(() => checkbox.click());
  expect(save().disabled).toBe(false);
  const reason = container!.querySelector(
    '[name="reason"]',
  ) as HTMLInputElement;
  expect(reason.getAttribute("aria-required")).toBe("true");
  expect(
    (container!.querySelector('[name="reference"]') as HTMLInputElement)
      .readOnly,
  ).toBe(true);
  act(() => save().click());
  await flushEffects();
  expect(executePageButtonAction).not.toHaveBeenCalled();
  expect(container!.textContent).toContain("Reason is required.");
  act(() => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(reason, "Damaged");
    reason.dispatchEvent(new Event("input", { bubbles: true }));
  });
  act(() => checkbox.click());
  expect(container!.querySelector('[name="reason"]')).toBeNull();
  act(() => checkbox.click());
  expect(
    (container!.querySelector('[name="reason"]') as HTMLInputElement).value,
  ).toBe("Damaged");
  act(() => save().click());
  await flushEffects();
  expect(executePageButtonAction).toHaveBeenCalled();
});

it("does not offer editable fields or actions before delayed record values arrive", async () => {
  let resolveLoad!: (value: any) => void;
  vi.mocked(loadFormData).mockReturnValue(
    new Promise((resolve) => {
      resolveLoad = resolve;
    }),
  );
  await act(async () => {
    root?.render(<DynamicForm pageName="create_order" />);
  });
  await flushEffects();
  expect(container?.querySelector("input")).toBeNull();
  expect(container?.querySelector("button")).toBeNull();
  expect(executePageButtonAction).not.toHaveBeenCalled();
  await act(async () => {
    resolveLoad({ values: { txt_ship_by_date: "2026-08-12" } });
  });
  const input = container!.querySelector<HTMLInputElement>(
    'input[name="txt_ship_by_date"]',
  )!;
  expect(input.value).toBe("2026-08-12");
  changeInput(input, "");
  const button = container!.querySelector<HTMLButtonElement>("button")!;
  await act(async () => {
    button.click();
  });
  expect(input.value).toBe("");
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(executePageButtonAction).not.toHaveBeenCalled();
});

it("ignores an old record load after navigating to another record", async () => {
  let resolveOld!: (value: any) => void;
  vi.mocked(loadFormData).mockReturnValueOnce(
    new Promise((resolve) => {
      resolveOld = resolve;
    }),
  );
  const oldParams = new URLSearchParams({ id: "old" });
  const newParams = new URLSearchParams({ id: "new" });
  await act(async () => {
    root?.render(<DynamicForm pageName="create_order" urlParams={oldParams} />);
  });
  await flushEffects();
  vi.mocked(loadFormData).mockResolvedValue({
    values: { txt_ship_by_date: "2026-08-15" },
  });
  await act(async () => {
    root?.render(<DynamicForm pageName="create_order" urlParams={newParams} />);
  });
  await flushEffects();
  await act(async () => {
    resolveOld({ values: { txt_ship_by_date: "2026-08-11" } });
  });
  expect(
    container!.querySelector<HTMLInputElement>(
      'input[name="txt_ship_by_date"]',
    )!.value,
  ).toBe("2026-08-15");
});

it("reports a failed selector independently and restores its searchable field after retry", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  configured.config.form_structure = [
    {
      type: "model_select",
      name: "location",
      label: "Location",
      lookup_source: "locations",
      model_select_limit: 2,
    },
    {
      type: "model_select",
      name: "owner",
      label: "Owner",
      lookup_source: "owners",
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  vi.mocked(fetchLookupOptions).mockImplementation(async (source) => {
    if (source === "locations") throw new Error("Unavailable");
    return { options: [{ value: "OWNER", label: "Working owner" }], count: 1 };
  });
  act(() => root?.render(<DynamicForm pageName="lookup_failure" />));
  await flushEffects();
  expect(container!.textContent).toContain("Unable to load options.");
  act(() =>
    container!.querySelector<HTMLInputElement>('input[name="owner"]')!.focus(),
  );
  expect(container!.textContent).toContain("Working owner");
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [
      { value: "A", label: "A" },
      { value: "B", label: "B" },
    ],
    count: 2,
  });
  await act(async () =>
    (container!.querySelector("button") as HTMLButtonElement).click(),
  );
  await flushEffects();
  expect(container!.textContent).not.toContain("Unable to load options.");
  expect(
    container!.querySelector('input[name="location"][role="combobox"]'),
  ).not.toBeNull();
  expect(container!.textContent).not.toContain("Search all options");
});

it("retains a saved selector value outside the loaded options instead of displaying it as blank", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  configured.config.form_structure = [
    {
      type: "model_select",
      name: "location",
      label: "Location",
      lookup_source: "locations",
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  vi.mocked(loadFormData).mockResolvedValue({
    values: { location: "LOCATION-1240" },
    autocomplete_texts: {},
  });
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [{ value: "LOCATION-0001", label: "First location" }],
    count: 1,
  });
  act(() => root?.render(<DynamicForm pageName="existing_location" />));
  await flushEffects();
  expect(
    (container!.querySelector('input[name="location"]') as HTMLInputElement)
      .value,
  ).toBe("LOCATION-1240");
});

it("searches beyond a source cap below the requested limit, preserving parameters, labels and stored IDs", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  configured.config.form_structure = [
    { type: "hidden", name: "order_id" },
    {
      type: "model_select",
      name: "owner_id",
      label: "Owner",
      lookup_source: "owners_active_for_order",
      lookup_params: { order_id: "order_id" },
      model_select_limit: 1000,
      required: true,
    },
    {
      type: "button",
      name: "save",
      id: "save",
      button_label: "Save",
      action: { type: "sql", sql: "SELECT 1" },
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  vi.mocked(loadFormData).mockResolvedValue({
    values: { order_id: "ORDER-A", owner_id: "SAVED-ID" },
    autocomplete_texts: {},
  });
  // A configured lookup can return fewer rows than requested without exposing
  // its own maximum. Search must remain available even in that case.
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [{ value: "SAVED-ID", label: "Saved owner label" }],
    count: 1,
  });
  vi.mocked(fetchLookup).mockResolvedValue([
    { id: "OWNER-1240", name: "Later owner" },
  ]);
  act(() => root?.render(<DynamicForm pageName="edit_owner_choice" />));
  await flushEffects();
  const buttons = () => Array.from(container!.querySelectorAll("button"));
  expect(container!.textContent).not.toContain("Search all options");
  const input = container!.querySelector<HTMLInputElement>(
    'input[name="owner_id"]',
  )!;
  expect(input.value).toBe("Saved owner label");
  await act(async () =>
    buttons()
      .find((button) => button.textContent === "Save")!
      .click(),
  );
  expect(executePageButtonAction).toHaveBeenLastCalledWith(
    "edit_owner_choice",
    "save",
    { form_data: { order_id: "ORDER-A", owner_id: "SAVED-ID" } },
    undefined,
  );
  changeInput(input, "OWNER-1240");
  expect(input.value).toBe("OWNER-1240");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(250);
  });
  expect(fetchLookup).toHaveBeenLastCalledWith(
    "owners_active_for_order",
    "OWNER-1240",
    8,
    { order_id: "ORDER-A" },
  );
  await act(async () =>
    buttons()
      .find((button) => button.textContent === "Save")!
      .click(),
  );
  expect(executePageButtonAction).toHaveBeenCalledTimes(1);
  act(() =>
    input.dispatchEvent(
      new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }),
    ),
  );
  act(() =>
    input.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    ),
  );
  await act(async () =>
    buttons()
      .find((button) => button.textContent === "Save")!
      .click(),
  );
  expect(executePageButtonAction).toHaveBeenLastCalledWith(
    "edit_owner_choice",
    "save",
    { form_data: { order_id: "ORDER-A", owner_id: "OWNER-1240" } },
    undefined,
  );
});

const dependentLookupConfig = (): PageConfig => ({
  ...pageConfig,
  config: {
    form_structure: [
      {
        type: "select",
        name: "owner_id",
        label: "Owner",
        options: [
          { value: "A", label: "Owner A" },
          { value: "B", label: "Owner B" },
        ],
      },
      {
        type: "model_select",
        name: "location_id",
        label: "Location",
        lookup_source: "owner_locations",
        lookup_params: { owner_id: "owner_id" },
        required: true,
      },
      {
        type: "button",
        name: "save",
        id: "save",
        button_label: "Save",
        action: { type: "sql", sql: "SELECT 1" },
      },
    ],
  },
});

it("clears a dependent dropdown after its editable owner context changes and blocks the previous selection", async () => {
  vi.mocked(getPageConfig).mockResolvedValue(dependentLookupConfig());
  vi.mocked(loadFormData).mockResolvedValue({
    values: { owner_id: "A", location_id: "A-LOCATION" },
    autocomplete_texts: {},
  });
  vi.mocked(fetchLookupOptions).mockImplementation(
    async (_source, options) => ({
      options: [
        {
          value: `${options?.params?.owner_id}-LOCATION`,
          label: "First location",
        },
        {
          value: `${options?.params?.owner_id}-OTHER`,
          label: "Other location",
        },
      ],
      count: 2,
    }),
  );
  act(() => root?.render(<DynamicForm pageName="dependent_lookup" />));
  await flushEffects();
  const location = () =>
    container!.querySelector<HTMLInputElement>('input[name="location_id"]')!;
  expect(location().value).toBe("First location");
  act(() => {
    const owner = container!.querySelector<HTMLSelectElement>(
      'select[name="owner_id"]',
    )!;
    owner.value = "B";
    owner.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flushEffects();
  expect(location().value).toBe("");
  act(() => location().focus());
  expect(container!.querySelectorAll('[role="option"]')).toHaveLength(2);
  const save = () =>
    Array.from(container!.querySelectorAll("button")).find(
      (button) => button.textContent === "Save",
    )!;
  await act(async () => save().click());
  expect(executePageButtonAction).not.toHaveBeenCalled();
  expect(container!.textContent).toContain("Location is required");
  act(() =>
    container!
      .querySelector('[role="option"]')!
      .dispatchEvent(new MouseEvent("mousedown", { bubbles: true })),
  );
  await act(async () => save().click());
  expect(executePageButtonAction).toHaveBeenLastCalledWith(
    "dependent_lookup",
    "save",
    { form_data: { owner_id: "B", location_id: "B-LOCATION" } },
    undefined,
  );
});

it("preserves a late-loaded dependent selection outside the options page as the initial context", async () => {
  let resolveLoad!: (value: any) => void;
  vi.mocked(getPageConfig).mockResolvedValue(dependentLookupConfig());
  vi.mocked(loadFormData).mockReturnValue(
    new Promise((resolve) => {
      resolveLoad = resolve;
    }),
  );
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [{ value: "FIRST", label: "First location" }],
    count: 1,
  });
  act(() => root?.render(<DynamicForm pageName="dependent_lookup" />));
  await flushEffects();
  expect(container!.querySelector("select")).toBeNull();
  await act(async () =>
    resolveLoad({
      values: { owner_id: "A", location_id: "A-LOCATION-1240" },
      autocomplete_texts: {},
    }),
  );
  await flushEffects();
  expect(
    container!.querySelector<HTMLInputElement>('input[name="location_id"]')!
      .value,
  ).toBe("A-LOCATION-1240");
  const save = Array.from(container!.querySelectorAll("button")).find(
    (button) => button.textContent === "Save",
  )!;
  await act(async () => save.click());
  expect(executePageButtonAction).toHaveBeenLastCalledWith(
    "dependent_lookup",
    "save",
    { form_data: { owner_id: "A", location_id: "A-LOCATION-1240" } },
    undefined,
  );
});

describe("DynamicForm app confirmation", () => {
  it("preserves form values on cancel and executes once only after confirmation", async () => {
    const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
    configured.config.form_structure[1].action.confirm =
      "Create this order and continue to its lines?";
    vi.mocked(getPageConfig).mockResolvedValue(configured);
    act(() =>
      root!.render(
        <>
          <DynamicForm pageName="create_order" />
          <AppDialogs />
        </>,
      ),
    );
    await flushEffects();
    const date =
      container!.querySelector<HTMLInputElement>('input[type="date"]')!;
    changeInput(date, "2026-08-09");
    const submit = Array.from(container!.querySelectorAll("button")).find(
      (button) => button.textContent === "Create Order",
    )!;
    await act(async () => submit.click());
    expect(executePageButtonAction).not.toHaveBeenCalled();
    expect(
      document.querySelector('[role="dialog"][aria-label="Create Order"]')!
        .textContent,
    ).toContain("Create this order and continue to its lines?");
    await act(async () =>
      Array.from(document.querySelectorAll("button"))
        .find((button) => button.textContent === "Cancel")!
        .click(),
    );
    expect(executePageButtonAction).not.toHaveBeenCalled();
    expect(date.value).toBe("2026-08-09");
    await act(async () => submit.click());
    const confirm = Array.from(
      document.querySelector('[role="dialog"]')!.querySelectorAll("button"),
    ).find((button) => button.textContent === "Create Order")!;
    await act(async () => {
      confirm.click();
      confirm.click();
    });
    expect(executePageButtonAction).toHaveBeenCalledOnce();
    expect(executePageButtonAction).toHaveBeenCalledWith(
      "create_order",
      "create",
      { form_data: { txt_ship_by_date: "2026-08-09" } },
      undefined,
    );
  });
});

it("loads initial options for existing autocomplete fields without requiring a search term", async () => {
  const configured = JSON.parse(JSON.stringify(pageConfig)) as PageConfig;
  configured.config.form_structure = [
    {
      type: "autocomplete",
      name: "location_type",
      label: "Location Type",
      lookup_source: "location_types",
    },
  ];
  vi.mocked(getPageConfig).mockResolvedValue(configured);
  vi.mocked(fetchLookupOptions).mockResolvedValue({
    options: [
      { value: "PICK", label: "Pick face" },
      { value: "BULK", label: "Bulk storage" },
    ],
    count: 2,
  });
  act(() => root?.render(<DynamicForm pageName="location_options" />));
  await flushEffects();
  act(() =>
    container!
      .querySelector<HTMLInputElement>('input[name="location_type"]')!
      .focus(),
  );
  expect(
    Array.from(container!.querySelectorAll('[role="option"]')).map(
      (option) => option.textContent,
    ),
  ).toEqual(["Pick face", "Bulk storage"]);
  expect(fetchLookup).not.toHaveBeenCalled();
});

describe("choosing from a list and saving", () => {
  const form = {
    ...pageConfig,
    config: { form_structure: [
      { label: "Team", name: "team", type: "model_select", lookup_source: "teams" },
      { action: { type: "sql", sql: "SELECT 1" }, button_label: "Save", id: "save", name: "save", type: "button" },
    ] },
  } as PageConfig;
  const open = async () => {
    vi.mocked(getPageConfig).mockResolvedValue(form);
    vi.mocked(loadFormData).mockResolvedValue({ values: {}, autocomplete_texts: {} } as any);
    vi.mocked(fetchLookupOptions).mockResolvedValue({ options: [], count: 0 });
    vi.mocked(executePageButtonAction).mockResolvedValue({ message: "Saved" } as any);
    await act(async () => { root?.render(<DynamicForm pageName="create_order" />); });
    await flushEffects();
    return container!.querySelector('input[name="team"]') as HTMLInputElement;
  };
  const save = () => act(async () => {
    Array.from(container!.querySelectorAll("button")).find((b) => b.textContent === "Save")!.click();
  });

  it("waits for a search that is still running, then saves the match", async () => {
    let finish!: (items: any[]) => void;
    const box = await open();
    vi.mocked(fetchLookup).mockReturnValue(new Promise((done) => { finish = done; }));
    act(() => box.focus());
    act(() => changeInput(box, "nights"));
    act(() => box.blur());
    await save();
    expect(executePageButtonAction).not.toHaveBeenCalled();
    expect(showFlash).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(250); });
    await act(async () => finish([{ id: "N", name: "Nights" }]));
    await flushEffects();
    expect(executePageButtonAction).toHaveBeenCalledTimes(1);
    expect(vi.mocked(executePageButtonAction).mock.calls[0][2]).toEqual({ form_data: expect.objectContaining({ team: "N" }) });
  });

  it("explains text that does not pick out one choice", async () => {
    const box = await open();
    vi.mocked(fetchLookup).mockResolvedValue([{ id: "A", name: "Days A" }, { id: "B", name: "Days B" }]);
    act(() => box.focus());
    act(() => changeInput(box, "days"));
    act(() => box.blur());
    await save();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(executePageButtonAction).not.toHaveBeenCalled();
    expect(container!.textContent).toContain("“days” does not match one choice. Choose from the list.");
  });
});
