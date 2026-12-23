import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";
import Login from "../../../gui/src/modules/Login";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});
const show = (passwordReset?: boolean) =>
  act(async () => root.render(<Login onLoginSuccess={() => {}} passwordReset={passwordReset} />));

it("links to the reset page only when the system can send email", async () => {
  await show(true);
  expect(container.querySelector("a")?.getAttribute("href")).toBe("/reset");
  expect(container.textContent).not.toContain("Ask an administrator");

  await show(false);
  expect(container.querySelector("a")).toBeNull();
  expect(container.textContent).toContain("Ask an administrator to reset it");

  await show(undefined);
  expect(container.textContent).not.toContain("Forgot");
});
