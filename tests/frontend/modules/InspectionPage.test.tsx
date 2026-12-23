import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("../../../gui/src/lib/inspection", () => ({
  inspectionGet: vi.fn(),
  inspectionList: vi.fn(),
  inspectionPost: vi.fn(),
}));
import { inspectionGet, inspectionList, inspectionPost } from "../../../gui/src/lib/inspection";
import InspectionPage from "../../../gui/src/modules/InspectionPage";
(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root, container: HTMLDivElement;
const step = {
  step_code: "damage",
  label: "Is it damaged?",
  step_type: "QUESTION",
  configuration: { answer_type: "boolean" },
};
const state = {
  id: 7,
  inspection_required: true,
  revision: 0,
  status: "PENDING",
  context: "QC",
  subject: { product_id: "P", quantity: 1, location_id: "QC" },
  profile: { name: "Return checks", steps: [step] },
  current_step: step,
  results: [],
  can_finish: false,
};
beforeEach(() => {
  vi.resetAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.replaceState(null, "", "/");
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});
const click = async (label: string) => {
  const b = Array.from(container.querySelectorAll("button")).find(
    (x) => x.textContent === label,
  )!;
  expect(b).toBeTruthy();
  await act(async () => b.click());
};
it("does not create an inspection on page load and honours nested page settings", async () => {
  vi.mocked(inspectionList).mockResolvedValue([{ id: "QC", name: "Quality", active: true }]);
  await act(async () =>
    root.render(
      <InspectionPage
        pageName="inspect"
        urlParams={new URLSearchParams("inventory_id=1")}
        pageConfig={{
          config: {
            header: { title: "Returns bench" },
            inspection: { return_page: "return_queue" },
          },
        }}
      />,
    ),
  );
  expect(inspectionPost).not.toHaveBeenCalled();
  expect(container.textContent).toContain("Returns bench");
  expect(container.querySelector("a")!.getAttribute("href")).toBe(
    "#/pages/return_queue",
  );
  vi.mocked(inspectionPost).mockResolvedValue({
    inspection_required: false,
    message: "No inspection configured",
  });
  await click("Start / resume inspection");
  expect(container.textContent).toContain("No inspection configured");
});
it("saves false as a real answer and retains a retry key after uncertain delivery", async () => {
  vi.mocked(inspectionGet).mockResolvedValue(state);
  await act(async () =>
    root.render(
      <InspectionPage
        pageName="inspect"
        urlParams={new URLSearchParams("inspection_id=7")}
      />,
    ),
  );
  await click("No");
  vi.mocked(inspectionPost)
    .mockRejectedValueOnce(new Error("Connection lost"))
    .mockResolvedValueOnce({
      ...state,
      revision: 1,
      current_step: null,
      can_finish: true,
      outcome: "ACCEPT",
    });
  await click("Save and continue");
  expect(container.textContent).toContain("Connection lost");
  await click("Save and continue");
  const calls = vi.mocked(inspectionPost).mock.calls;
  expect(calls[0][1]).toEqual(calls[1][1]);
  expect(calls[0][1]).toMatchObject({
    answer: false,
    revision: 0,
    step_code: "damage",
  });
  expect(container.textContent).toContain("Finish inspection");
});
it("shows completed inspection history without offering action buttons", async () => {
  vi.mocked(inspectionGet).mockResolvedValue({
    ...state,
    status: "COMPLETED",
    current_step: null,
    outcome: "RESTOCK",
  });
  await act(async () =>
    root.render(
      <InspectionPage
        pageName="inspect"
        urlParams={new URLSearchParams("inspection_id=7")}
      />,
    ),
  );
  expect(container.textContent).toContain("Inspection completed");
  expect(container.textContent).not.toContain("Save and continue");
});
