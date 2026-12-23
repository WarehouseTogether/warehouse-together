import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  changeOwnPassword: vi.fn(),
  getGettingStarted: vi.fn(),
  hideGettingStarted: vi.fn(),
}));
vi.mock("../../../gui/src/lib/api", () => api);
import GettingStarted from "../../../gui/src/components/GettingStarted";
import ChooseOwnPassword from "../../../gui/src/modules/ChooseOwnPassword";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  Object.values(api).forEach((call) => call.mockReset().mockResolvedValue({ status: "ok" }));
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});
const render = (node: React.ReactNode) => act(async () => root.render(node));
const type = (label: string, value: string) =>
  act(async () => {
    const id = [...container.querySelectorAll("label")].find((item) => item.textContent === label)!.htmlFor;
    const input = document.getElementById(id) as HTMLInputElement;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
const submit = () => act(async () => container.querySelector("form")!.requestSubmit());
const click = (text: string) =>
  act(async () => [...container.querySelectorAll("button")].find((item) => item.textContent?.trim() === text)!.click());

it("does not ask again for the password just used to sign in", async () => {
  const onDone = vi.fn();
  await render(<ChooseOwnPassword email="a@example.com" signInPassword="temporary-1" onDone={onDone} />);
  expect(container.textContent).not.toContain("Temporary password");

  await type("New password", "temporary-1");
  await type("Type it again", "temporary-1");
  await submit();
  expect(container.textContent).toContain("different from the temporary one");

  await type("New password", "my-own-password");
  await submit();
  expect(container.textContent).toContain("not the same");
  expect(api.changeOwnPassword).not.toHaveBeenCalled();

  await type("Type it again", "my-own-password");
  await submit();
  expect(api.changeOwnPassword).toHaveBeenCalledWith({
    current_password: "temporary-1",
    new_password: "my-own-password",
  });
  expect(onDone).toHaveBeenCalledOnce();
});

it("asks for the temporary password after a page reload", async () => {
  await render(<ChooseOwnPassword email="a@example.com" onDone={vi.fn()} />);
  await type("Temporary password", "temporary-1");
  await type("New password", "my-own-password");
  await type("Type it again", "my-own-password");
  await submit();
  expect(api.changeOwnPassword.mock.calls[0][0].current_password).toBe("temporary-1");
});

it("lists what is left to set up and opens the right page", async () => {
  api.getGettingStarted.mockResolvedValue({
    steps: [
      { key: "locations", done: false },
      { key: "items", done: true },
      { key: "email", done: false },
    ],
  });
  const onNavigate = vi.fn();
  await render(<GettingStarted pages={new Set(["locations", "items", "data_import_new"])} onNavigate={onNavigate} />);
  expect(container.textContent).toContain("1 of 2 done");
  expect(container.textContent).not.toContain("Set up email");
  await click("Open");
  await click("Import a file");
  expect(onNavigate.mock.calls.map(([route]) => route.pageName)).toEqual(["locations", "data_import_new"]);
  await click("Hide this");
  expect(api.hideGettingStarted).toHaveBeenCalledOnce();
  expect(container.innerHTML).toBe("");
});

it("shows nothing once everything is set up", async () => {
  api.getGettingStarted.mockResolvedValue({ steps: [{ key: "items", done: true }] });
  await render(<GettingStarted pages={new Set(["items"])} onNavigate={vi.fn()} />);
  expect(container.innerHTML).toBe("");
});
