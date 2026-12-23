import { describe, expect, it } from "vitest";
import { roleDisplayName } from "../../../gui/src/lib/roles";

describe("group presentation", () => {
  it("shows friendly built-in labels and retains custom group names", () => {
    expect(
      ["admin", "superuser", "operative", "stock_control", "custom shift"].map(
        roleDisplayName,
      ),
    ).toEqual([
      "Admin",
      "Superuser",
      "Operative",
      "Stock Control",
      "custom shift",
    ]);
  });
});
