import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../gui/src/lib/api", () => ({
  getTableData: vi.fn(),
  listAreas: vi.fn(),
  listAreaZoneMappings: vi.fn(),
}));
const openOverlay = vi.hoisted(() => vi.fn());
vi.mock("../../../gui/src/providers/PageSystemContext", () => ({
  usePageSystem: () => ({ openOverlay, dataRefreshToken: 0 }),
}));
vi.mock("../../../gui/src/modules/warehouse3d/WarehouseScene", () => ({
  default: ({ locations, onSelect, highlightedIds }: any) => (
    <button
      data-testid="scene"
      data-highlighted={
        highlightedIds ? Array.from(highlightedIds).join(",") : "all"
      }
      onClick={() => onSelect(locations[0].id)}
    >
      Scene: {locations.length}
    </button>
  ),
}));
import {
  getTableData,
  listAreas,
  listAreaZoneMappings,
  type PageConfig,
} from "../../../gui/src/lib/api";
import {
  loadLocations,
  parseLocation,
} from "../../../gui/src/modules/warehouse3d/data";
import Warehouse3DPage from "../../../gui/src/modules/Warehouse3DPage";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
const mapped = {
  id: "A-01",
  zone_id: "A",
  x: "0",
  y: "-2.5",
  z: "1.2",
  length: "1.3",
  width: 1,
  height: 2,
};
const config = {
  page: { alias: "Warehouse 3D" },
  config: {
    warehouse_3d: { source_page: "geometry", edit_page: "edit_geometry" },
  },
} as PageConfig;

describe("location geometry contract", () => {
  it("accepts database decimal strings, zero origins and negative floor coordinates", () => {
    expect(parseLocation(mapped)?.geometry).toMatchObject({
      x: 0,
      y: -2.5,
      z: 1.2,
      length: 1.3,
    });
  });
  it.each([null, undefined, "", " ", "bad", Infinity, true])(
    "does not invent a coordinate for %s",
    (value) => {
      expect(parseLocation({ ...mapped, x: value })?.geometry).toBeNull();
    },
  );
  it.each([0, -1, null, "NaN"])("rejects invalid dimensions %s", (value) => {
    expect(parseLocation({ ...mapped, height: value })?.geometry).toBeNull();
  });
  it("loads all pages even when the server caps page size", async () => {
    vi.mocked(getTableData)
      .mockResolvedValueOnce({ data: [mapped], recordsFiltered: 2 } as any)
      .mockResolvedValueOnce({
        data: [{ ...mapped, id: "B-02" }],
        recordsFiltered: 2,
      } as any);
    const result = await loadLocations(
      "geometry",
      new URLSearchParams("area=MAIN&start=999"),
      () => false,
    );
    expect(result.rows).toHaveLength(2);
    expect(getTableData).toHaveBeenLastCalledWith(
      "geometry",
      expect.objectContaining({ start: 1, area: "MAIN" }),
    );
  });
  it("rejects a partial response instead of silently showing an incomplete warehouse", async () => {
    vi.mocked(getTableData).mockResolvedValue({
      data: [],
      recordsFiltered: 5,
    } as any);
    await expect(
      loadLocations("geometry", new URLSearchParams(), () => false),
    ).rejects.toThrow("before all rows");
  });
  it("rejects duplicate IDs from an unsuitable source query", async () => {
    vi.mocked(getTableData).mockResolvedValue({
      data: [mapped, mapped],
      recordsFiltered: 2,
    } as any);
    await expect(
      loadLocations("geometry", new URLSearchParams(), () => false),
    ).rejects.toThrow("unique location ID");
  });
});

describe("Warehouse 3D page", () => {
  let container: HTMLDivElement;
  let root: Root;
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listAreas).mockResolvedValue({
      data: [
        { id: "PICK", name: "Picking" },
        { id: "EMPTY", name: "Empty area" },
      ],
      meta: { page: { total_pages: 1 } },
    });
    vi.mocked(listAreaZoneMappings).mockResolvedValue({
      data: [{ area_id: "PICK", zone_id: "A" }],
      meta: { page: { total_pages: 1 } },
    });
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
    vi.mocked(getTableData).mockResolvedValue({
      data: [mapped, { id: "B-02", zone_id: "B" }],
      recordsFiltered: 2,
    } as any);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
  });
  const render = async () => {
    await act(async () =>
      root.render(
        <Warehouse3DPage
          pageName="warehouse"
          pageConfig={config}
          urlParams={new URLSearchParams()}
        />,
      ),
    );
  };
  const click = async (label: string) => {
    const button = Array.from(container.querySelectorAll("button")).find(
      (item) => item.textContent?.includes(label),
    )!;
    expect(button).toBeTruthy();
    await act(async () => button.click());
  };
  it("renders only measured locations and opens the existing form for an unmapped location", async () => {
    await render();
    expect(container.textContent).toContain("Scene: 1");
    expect(container.textContent).toContain("1 locations need valid");
    await click("B-02");
    await click("Edit geometry");
    expect(openOverlay).toHaveBeenCalledWith(
      expect.objectContaining({
        page: "edit_geometry",
        params: new URLSearchParams("location_id=B-02"),
      }),
    );
  });
  it("selects boxes and filters by zone", async () => {
    await render();
    await click("Scene:");
    expect(container.textContent).toContain("0 / -2.5 / 1.2");
    const select = container.querySelector(
      'select[aria-label="Filter by zone"]',
    )!;
    await act(async () => {
      select.value = "B";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(container.textContent).toContain("Scene: 1");
    expect(
      container
        .querySelector('[data-testid="scene"]')
        ?.getAttribute("data-highlighted"),
    ).toBe("");
  });
  it("highlights an area's assigned zones while retaining the full scene", async () => {
    await render();
    const select = container.querySelector(
      'select[aria-label="Highlight by area"]',
    )! as HTMLSelectElement;
    await act(async () => {
      select.value = "PICK";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(container.textContent).toContain("Scene: 1");
    expect(
      container
        .querySelector('[data-testid="scene"]')
        ?.getAttribute("data-highlighted"),
    ).toBe("A-01");
    expect(container.textContent).toContain("1 highlighted");
    await act(async () => {
      select.value = "EMPTY";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(container.textContent).toContain("Scene: 1");
    expect(container.textContent).toContain("0 highlighted");
    await act(async () => {
      select.value = "";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(
      container
        .querySelector('[data-testid="scene"]')
        ?.getAttribute("data-highlighted"),
    ).toBe("all");
  });
  it("keeps zone highlighting available when areas cannot load", async () => {
    vi.mocked(listAreas).mockRejectedValueOnce(new Error("Unavailable"));
    await render();
    expect(container.textContent).toContain("Areas could not be loaded");
    expect(container.textContent).toContain("Scene: 1");
    expect(
      (
        container.querySelector(
          'select[aria-label="Highlight by area"]',
        ) as HTMLSelectElement
      ).disabled,
    ).toBe(true);
  });
  it("selects a deep-linked location without filtering the source warehouse", async () => {
    await act(async () =>
      root.render(
        <Warehouse3DPage
          pageName="warehouse"
          pageConfig={config}
          urlParams={new URLSearchParams("location_id=A-01")}
        />,
      ),
    );
    expect(container.textContent).toContain("0 / -2.5 / 1.2");
    expect(container.textContent).toContain("B-02");
    expect(getTableData).toHaveBeenCalledWith(
      "geometry",
      expect.not.objectContaining({ location_id: "A-01" }),
    );
    expect(container.textContent).not.toContain("Try sample layout");
    expect(container.textContent).not.toContain("Explore locations");
    expect(container.querySelector("h1")).toBeNull();
  });
  it("explains when a linked location is outside the mapped layout", async () => {
    await act(async () =>
      root.render(
        <Warehouse3DPage
          pageName="warehouse"
          pageConfig={config}
          urlParams={new URLSearchParams("location_id=INB")}
        />,
      ),
    );
    expect(container.textContent).toContain(
      "Location INB is not included in this 3D layout.",
    );
  });
  it("shows permission failures and can retry", async () => {
    vi.mocked(getTableData).mockRejectedValueOnce(
      new Error("Permission denied"),
    );
    await render();
    expect(container.querySelector('[role="alert"]')?.textContent).toContain(
      "Permission denied",
    );
    await click("Retry");
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(container.textContent).toContain("Scene: 1");
  });
  it("shows an empty warehouse without automatically inventing locations", async () => {
    vi.mocked(getTableData).mockResolvedValue({
      data: [],
      recordsFiltered: 0,
    } as any);
    await render();
    expect(container.textContent).toContain("No locations found");
    expect(container.querySelector('[data-testid="scene"]')).toBeNull();
  });
});
