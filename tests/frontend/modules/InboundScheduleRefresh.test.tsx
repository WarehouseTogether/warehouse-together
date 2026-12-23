import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, expect, it, vi } from "vitest";
import InboundSchedulePage from "../../../gui/src/modules/InboundSchedulePage";
import { PageSystemProvider } from "../../../gui/src/providers/PageSystemProvider";
import { usePageSystem } from "../../../gui/src/providers/PageSystemContext";
import {
  listInboundShipments,
  listReceivingSlots,
} from "../../../gui/src/lib/api";

vi.mock("../../../gui/src/lib/api", () => ({
  listClients: vi.fn(async () => ({ data: [] })),
  listReceivingSlots: vi.fn(async () => ({ data: [] })),
  listInboundShipments: vi.fn(async () => ({ data: [] })),
  updateInboundShipmentSchedule: vi.fn(),
}));

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
beforeEach(() => vi.clearAllMocks());

function Screen() {
  const { refreshPages, refreshData, openOverlay } = usePageSystem();
  return (
    <>
      <button data-action="pages" onClick={refreshPages}>
        Refresh pages
      </button>
      <button data-action="data" onClick={refreshData}>
        Refresh data
      </button>
      <button
        data-action="open"
        onClick={() =>
          openOverlay({
            mode: "modal",
            title: "Schedule shipment",
            page: "add_scheduled_inbound_shipment",
            params: new URLSearchParams(),
          })
        }
      >
        Open scheduling form
      </button>
      <InboundSchedulePage
        pageName="inbound_schedule"
        urlParams={new URLSearchParams("date=2026-09-28")}
        pageConfig={
          {
            page: { name: "inbound_schedule", type: "inbound_schedule" },
            config: {},
          } as any
        }
      />
    </>
  );
}

it.each(["pages", "data", "close_and_refresh"])(
  "reloads the mounted calendar after %s without changing the selected date",
  async (action) => {
    const element = document.createElement("div");
    document.body.appendChild(element);
    const root = createRoot(element);
    try {
      await act(async () => {
        root.render(
          <PageSystemProvider>
            <Screen />
          </PageSystemProvider>,
        );
      });
      expect(listInboundShipments).toHaveBeenCalledTimes(1);
      const initialQuery = vi
        .mocked(listInboundShipments)
        .mock.calls[0][0]!.toString();
      if (action === "close_and_refresh") {
        await act(async () => {
          element
            .querySelector<HTMLButtonElement>('[data-action="open"]')!
            .click();
        });
      }
      await act(async () => {
        if (action === "close_and_refresh") {
          window.dispatchEvent(
            new MessageEvent("message", {
              data: { type: "embedded:close_and_refresh" },
            }),
          );
        } else {
          element
            .querySelector<HTMLButtonElement>(`[data-action="${action}"]`)!
            .click();
        }
      });
      expect(listInboundShipments).toHaveBeenCalledTimes(2);
      expect(listReceivingSlots).toHaveBeenCalledTimes(2);
      expect(vi.mocked(listInboundShipments).mock.calls[1][0]!.toString()).toBe(
        initialQuery,
      );
    } finally {
      await act(async () => {
        root.unmount();
      });
      element.remove();
    }
  },
);
