import { describe, expect, it, vi } from "vitest";

import {
  enqueueShipmentScheduleUpdate,
  horizontalBookingGridStyle,
} from "../../../gui/src/modules/InboundSchedulePage";

describe("inbound schedule horizontal layout", () => {
  it("pins every booking to its dock row regardless of shipment ordering", () => {
    expect(horizontalBookingGridStyle({ startSlot: 12, span: 4 })).toEqual({
      gridColumn: "13 / span 4",
      gridRow: 1,
    });
  });
});

const deferred = <T>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
};

describe("inbound schedule move queue", () => {
  it("sends repeated moves for one shipment in the order they were made", async () => {
    const queues = new Map<string, Promise<unknown>>();
    const first = deferred<string>();
    const second = deferred<string>();
    const firstUpdate = vi.fn(() => first.promise);
    const secondUpdate = vi.fn(() => second.promise);

    const firstRequest = enqueueShipmentScheduleUpdate(queues, "SHIP-1", firstUpdate);
    const secondRequest = enqueueShipmentScheduleUpdate(queues, "SHIP-1", secondUpdate);
    await Promise.resolve();
    await Promise.resolve();

    expect(firstUpdate).toHaveBeenCalledOnce();
    expect(secondUpdate).not.toHaveBeenCalled();

    first.resolve("first saved");
    await expect(firstRequest).resolves.toBe("first saved");
    await Promise.resolve();
    await Promise.resolve();
    expect(secondUpdate).toHaveBeenCalledOnce();

    second.resolve("second saved");
    await expect(secondRequest).resolves.toBe("second saved");
    await Promise.resolve();
    expect(queues.has("SHIP-1")).toBe(false);
  });

  it("continues with the latest move if an earlier move fails", async () => {
    const queues = new Map<string, Promise<unknown>>();
    const first = deferred<string>();
    const secondUpdate = vi.fn(async () => "latest saved");

    const firstRequest = enqueueShipmentScheduleUpdate(queues, "SHIP-1", () => first.promise);
    const secondRequest = enqueueShipmentScheduleUpdate(queues, "SHIP-1", secondUpdate);
    await Promise.resolve();
    first.reject(new Error("first failed"));

    await expect(firstRequest).rejects.toThrow("first failed");
    await expect(secondRequest).resolves.toBe("latest saved");
    expect(secondUpdate).toHaveBeenCalledOnce();
  });
});
