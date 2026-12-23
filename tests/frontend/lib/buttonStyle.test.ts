import { describe, expect, it } from "vitest";
import {
  colourInputValue,
  DEFAULT_BUTTON_COLOUR,
  getButtonTextColour,
} from "../../../gui/src/lib/buttonStyle";

describe("button colour helpers", () => {
  it("provides a picker-safe default and normalises configured colours", () => {
    expect(colourInputValue()).toBe(DEFAULT_BUTTON_COLOUR);
    expect(colourInputValue("#abc")).toBe("#aabbcc");
    expect(colourInputValue("rgb(255, 0, 16)")).toBe("#ff0010");
  });

  it("chooses readable text for light and dark buttons", () => {
    expect(getButtonTextColour("#ffffff")).toBe("#0f172a");
    expect(getButtonTextColour("#111827")).toBe("#fff");
    expect(getButtonTextColour("not-a-colour")).toBe("#fff");
  });
});
