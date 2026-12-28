import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { http, HttpError } from "../../../gui/src/lib/http";
import { agentChat, openChatsFor } from "../../../gui/src/lib/agentChat";
import AgentPage, { Answer } from "../../../gui/src/modules/AgentPage";

vi.mock("../../../gui/src/lib/http", () => ({
  http: { post: vi.fn(), get: vi.fn(), put: vi.fn(), delete: vi.fn() },
  HttpError: class extends Error {
    constructor(
      public status: number,
      message: string,
    ) {
      super(message);
    }
  },
}));

const post = vi.mocked(http.post);
const get = vi.mocked(http.get);
const put = vi.mocked(http.put);
const step = (change: object) => ({
  reply: "",
  history: [],
  activity: [],
  approval: null,
  done: false,
  ...change,
});
const change = {
  kind: "change",
  token: "secret-token",
  action: "Put On Hold",
  title: "Orders",
  details: [{ label: "Reason", value: "Waiting", from_assistant: true }],
};
let host: HTMLElement;
let root: Root;
const start = vi.fn();
const page = (agent = {}) =>
  ({
    config: {
      parameters: { order_id: {} },
      agent: { can_change: true, examples: ["What is late?"], ...agent },
    },
  }) as any;
const send = (text: string) => agentChat("helper").send(text);
const show = (props = {}) =>
  act(async () =>
    root.render(
      <AgentPage
        pageName="helper"
        urlParams={new URLSearchParams()}
        pageConfig={page()}
        onStartProcess={start}
        {...props}
      />,
    ),
  );
const button = (name: string) =>
  [...host.querySelectorAll("button")].find(
    (b) => b.textContent?.trim() === name,
  )!;
const bodies = () =>
  post.mock.calls.map(([url, body]) => [url, body as any] as const);

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  post.mockReset();
  put.mockReset().mockResolvedValue({ saved: true });
  get.mockReset().mockResolvedValue({ conversations: [] });
  start.mockReset();
  openChatsFor(2);
  openChatsFor(1);
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await show();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Agent page", () => {
  it("carries on until there is an answer, then shows it", async () => {
    post
      .mockResolvedValueOnce(
        step({
          activity: [{ tool: "read", about: "order_headers", failed: false }],
          history: [1],
        }),
      )
      .mockResolvedValueOnce(
        step({
          reply: "3 orders are late.",
          done: true,
          run: { used: 1200, limit: 1000000 },
        }),
      );
    await act(async () => void (await send("Which orders are late?")));
    expect(host.textContent).toContain("Read order headers");
    expect(host.textContent).toContain("3 orders are late.");
    expect(host.textContent).toContain("1,200 of 1,000,000 tokens");
    expect(bodies()[1][1].history).toEqual([1]);
    expect(bodies()[0][1].runId).toBe(bodies()[1][1].runId);
  });

  it("changes nothing until the user approves, and sends one approval", async () => {
    post.mockResolvedValueOnce(step({ approval: change }));
    await act(async () => void (await send("Hold SO-1")));
    expect(host.textContent).toContain("Filled in by the assistant");
    expect(post).toHaveBeenCalledTimes(1);
    post
      .mockResolvedValueOnce({
        done: true,
        message: "One-time code 123",
        private: true,
      })
      .mockResolvedValueOnce(step({ reply: "It is on hold.", done: true }));
    const approve = button("Allow once");
    await act(async () => {
      approve.click();
      approve.click();
    });
    expect(bodies().filter(([url]) => url.endsWith("/commit"))).toEqual([
      [
        "/gui/page/helper/agent/commit",
        expect.objectContaining({ token: "secret-token" }),
      ],
    ]);
    expect(host.textContent).toContain("One-time code 123");
    const sent = JSON.stringify(bodies()[2][1]);
    expect(sent).toContain('"decision":"done"');
    expect(sent).not.toContain("One-time code");
    expect(sent).not.toContain("secret-token");
  });

  it("does not call a lost result a failure", async () => {
    for (const [error, text] of [
      [new HttpError(409, "The record has changed."), "Not done: Put On Hold"],
      [new HttpError(500, "x"), "Check this: Put On Hold"],
      [new TypeError("Failed to fetch"), "Check this: Put On Hold"],
    ] as const) {
      post.mockResolvedValueOnce(step({ approval: change }));
      await act(async () => void (await send("Hold it")));
      post
        .mockRejectedValueOnce(error)
        .mockResolvedValueOnce(step({ done: true }));
      await act(async () => button("Allow once").click());
      expect(host.textContent).toContain(text);
    }
  });

  it("tells the assistant when a change is declined or passed over", async () => {
    post
      .mockResolvedValueOnce(step({ approval: change }))
      .mockResolvedValueOnce(step({ reply: "OK", done: true }));
    await act(async () => void (await send("Hold it")));
    await act(async () => button("Do not do this").click());
    expect(bodies()[1][1].decisions[0].decision).toBe("declined");
    post
      .mockResolvedValueOnce(step({ approval: change }))
      .mockResolvedValueOnce(step({ reply: "OK", done: true }));
    await act(async () => void (await send("Hold it")));
    await act(async () => void (await send("Actually, no")));
    expect(bodies()[3][1].decisions).toHaveLength(2);
    expect(bodies().some(([url]) => url.endsWith("/commit"))).toBe(false);
  });

  it("opens a handset process only when asked to", async () => {
    post.mockResolvedValueOnce(
      step({
        approval: { kind: "handset", process: 29, action: "Open PO Receive" },
      }),
    );
    await act(async () => void (await send("Receive a PO")));
    expect(start).not.toHaveBeenCalled();
    await act(async () => button("Open PO Receive").click());
    expect(start).toHaveBeenCalledWith(29);
  });

  it("never shows one person the last person’s conversation", async () => {
    post.mockResolvedValueOnce(step({ reply: "Private answer", done: true }));
    await act(async () => void (await send("Question")));
    openChatsFor(2);
    await show();
    expect(host.textContent).not.toContain("Private answer");
  });

  it("shows tables, keeps links inside the application and loads no image", async () => {
    const text =
      "| Order |\n| --- |\n| SO-1 |\n\n[Orders](#/pages/order_headers) [bad](https://evil.test/?q=1) ![x](https://evil.test/p.png)";
    await act(async () => root.render(<Answer>{text}</Answer>));
    expect(host.querySelector("td")?.textContent).toBe("SO-1");
    expect(
      [...host.querySelectorAll("a")].map((a) => a.getAttribute("href")),
    ).toEqual(["#/pages/order_headers"]);
    expect(host.querySelector("img")).toBeNull();
  });

  it("says when the provider is slow, then offers to try again from where it was", async () => {
    vi.useFakeTimers();
    let fail!: (error: Error) => void;
    post
      .mockResolvedValueOnce(step({ history: ["found"] }))
      .mockImplementationOnce(
        () => new Promise((_, reject) => (fail = reject)),
      );
    await act(async () => void send("What is due in?"));
    await act(async () => vi.advanceTimersByTime(12_000));
    expect(host.textContent).toContain("Google is slow to answer (12 seconds)");
    await act(async () => fail(new HttpError(503, "Google timed out.")));
    vi.useRealTimers();
    expect(host.textContent).not.toContain("Working");
    post.mockResolvedValueOnce(step({ reply: "PO-1", done: true }));
    await act(async () => button("Try again").click());
    expect(bodies()[2][1].history).toEqual(["found"]);
    expect(host.textContent).toContain("PO-1");
    expect(host.textContent).not.toContain("timed out");
  });

  it("keeps a separate conversation for each record and sends only declared parameters", async () => {
    post.mockResolvedValue(step({ reply: "About SO-1", done: true }));
    await show({ urlParams: new URLSearchParams("order_id=SO-1&tab=2") });
    await act(
      async () =>
        void (await agentChat("helper", { order_id: "SO-1" }).send("Status?")),
    );
    expect(bodies()[0][1].params).toEqual({ order_id: "SO-1" });
    expect(host.textContent).toContain("About SO-1");
    await show({ urlParams: new URLSearchParams("order_id=SO-2") });
    expect(host.textContent).not.toContain("About SO-1");
  });

  it("uses the model the page fixes and does not promise changes it cannot make", async () => {
    await show({ pageConfig: page({ model: "openai", can_change: false }) });
    expect(host.querySelector("select")).toBeNull();
    expect(host.textContent).toContain("sent to OpenAI");
    expect(host.textContent).toContain("It cannot change anything");
  });

  it("lets another agent do the work, asks the user, and reports back what was decided", async () => {
    const asking = {
      agent: "orders_desk",
      title: "Orders desk",
      message: "Hold SO-1",
    };
    post
      .mockResolvedValueOnce(
        step({
          asking,
          history: [
            { name: "ask", result: { waiting_for_agent: "orders_desk" } },
          ],
        }),
      )
      .mockResolvedValueOnce(
        step({ approval: change, history: [{ name: "prepare" }] }),
      )
      .mockResolvedValueOnce({ done: true, message: "Held." })
      .mockResolvedValueOnce(step({ reply: "SO-1 is held.", done: true }))
      .mockResolvedValueOnce(step({ reply: "All done.", done: true }));
    await act(async () => void (await send("Hold SO-1 please")));
    expect(host.textContent).toContain("Asked Orders desk");
    expect(host.textContent).toContain("Asked by Orders desk");
    await act(async () => button("Allow once").click());
    const [first, second, commit, third, last] = bodies();
    expect(second[0]).toBe("/gui/page/orders_desk/agent/step");
    expect(second[1]).toMatchObject({
      chain: ["helper"],
      messages: [{ role: "user", text: "Hold SO-1" }],
      history: [],
    });
    expect(second[1].runId).toBe(first[1].runId);
    expect(second[1].conversationId).not.toBe(first[1].conversationId);
    expect(commit[0]).toBe("/gui/page/orders_desk/agent/commit");
    expect(third[1].decisions[0]).toMatchObject({ decision: "done" });
    expect(last[0]).toBe("/gui/page/helper/agent/step");
    expect(last[1].messages).toEqual([
      { role: "user", text: "Hold SO-1 please" },
    ]);
    expect(last[1].history[0].result).toEqual({
      agent: "orders_desk",
      answer: "SO-1 is held.",
      changes: [{ action: "Put On Hold", outcome: "done", message: "Held." }],
    });
    expect(host.textContent).toContain("All done.");
    // Asked again, it remembers the first request.
    post
      .mockResolvedValueOnce(
        step({
          asking: { ...asking, message: "And SO-2" },
          history: [{ name: "ask", result: {} }],
        }),
      )
      .mockResolvedValueOnce(step({ reply: "Yes.", done: true }))
      .mockResolvedValueOnce(step({ reply: "Yes.", done: true }));
    await act(async () => void (await send("SO-2 too")));
    expect(bodies()[6][1].messages.map((m: any) => m.text)).toEqual([
      "Hold SO-1",
      "SO-1 is held.",
      "And SO-2",
    ]);
    expect(put.mock.calls.map(([url]) => url)).toContain(
      `/gui/page/orders_desk/agent/conversations/${second[1].conversationId}`,
    );
  });

  it("takes the work back when the user says something else", async () => {
    post
      .mockResolvedValueOnce(
        step({
          asking: { agent: "b", title: "B", message: "Go" },
          history: [{ name: "ask" }],
        }),
      )
      .mockResolvedValueOnce(step({ approval: change }))
      .mockResolvedValueOnce(step({ reply: "Fine.", done: true }));
    await act(async () => void (await send("Go")));
    await act(async () => void (await send("No, leave it")));
    const [url, body] = bodies()[2];
    expect(url).toBe("/gui/page/helper/agent/step");
    expect(body.history[0].result).toMatchObject({
      answer: "",
      changes: [{ outcome: "declined" }],
    });
  });

  it("brings back the last conversation, without the approval that was waiting", async () => {
    post.mockResolvedValueOnce(step({ reply: "Shall I?", approval: change }));
    await act(async () => void (await send("Hold SO-1")));
    const [url, saved] = put.mock.calls[put.mock.calls.length - 1] as [
      string,
      any,
    ];
    expect(JSON.stringify(saved)).not.toContain("secret-token");
    const id = url.split("/").pop()!;
    openChatsFor(3);
    openChatsFor(1);
    get.mockImplementation(async (path: string) =>
      path.endsWith("/conversations")
        ? {
            conversations: [
              {
                id,
                title: "Hold SO-1",
                asked_by: null,
                params: {},
                updated_at: "2026-12-25T10:00:00Z",
              },
            ],
          }
        : { state: saved.state },
    );
    await act(async () => root.render(<div />));
    await show();
    expect(host.textContent).toContain("Shall I?");
    expect(host.textContent).toContain("Nothing was done");
    expect(host.querySelector('[aria-label="Approval needed"]')).toBeNull();
    await act(async () => button("New chat").click());
    expect(host.textContent).not.toContain("Shall I?");
    await act(async () => button("Earlier chats").click());
    await act(async () =>
      (
        host.querySelector('[aria-label="Earlier chats"] button') as HTMLElement
      ).click(),
    );
    expect(host.textContent).toContain("Shall I?");
  });

  it("does not save a message that is only shown once", async () => {
    post
      .mockResolvedValueOnce(step({ approval: change }))
      .mockResolvedValueOnce({
        done: true,
        message: "Password: hunter2",
        private: true,
      })
      .mockResolvedValueOnce(step({ reply: "Done.", done: true }));
    await act(async () => void (await send("Reset it")));
    await act(async () => button("Allow once").click());
    expect(host.textContent).toContain("hunter2");
    expect(JSON.stringify(put.mock.calls)).not.toContain("hunter2");
  });

  describe("Always allow", () => {
    const always = {
      key: "page:order_hold:save",
      about: "Put On Hold on Orders, for any record and any values",
    };
    const allowed = { ...change, always };
    const other = {
      ...allowed,
      token: "other",
      always: { ...always, key: "page:orders:cancel" },
    };
    const commits = () => bodies().filter(([url]) => url.endsWith("/commit"));
    const ok = { done: true, message: "Held." };
    const allow = async (...next: object[]) => {
      post.mockResolvedValueOnce(step({ approval: allowed }));
      await act(async () => void (await send("Hold these")));
      next.forEach((answer) => post.mockResolvedValueOnce(answer));
      await act(async () => button("Always allow in this chat").click());
    };

    it("makes the same kind of change without asking, shows each one, and asks about any other kind", async () => {
      await allow(
        ok,
        step({ approval: { ...allowed, token: "second" } }),
        ok,
        step({ approval: { ...allowed, token: "third" } }),
        ok,
        step({ approval: other }),
      );
      expect(commits().map(([, body]) => [body.token, body.always])).toEqual([
        ["secret-token", false],
        ["second", true],
        ["third", true],
      ]);
      expect(
        host.textContent!.split("Orders · Reason: Waiting").length - 1,
      ).toBe(2);
      expect(button("Allow once")).toBeTruthy();
      // One run, so automatic changes cannot get round its limits.
      const steps = bodies().filter(([url]) => url.endsWith("/step"));
      expect(new Set(steps.slice(1).map(([, body]) => body.runId)).size).toBe(
        1,
      );
      expect(JSON.stringify(steps)).not.toContain("page:order_hold:save");
      expect(JSON.stringify(put.mock.calls)).not.toContain(
        "page:order_hold:save",
      );
    });

    it("asks again when told to, after a problem, and in a new chat", async () => {
      const asks = async () => {
        post.mockResolvedValueOnce(step({ approval: allowed }));
        const before = commits().length;
        await act(async () => void (await send("Another")));
        expect(commits()).toHaveLength(before);
        expect(button("Allow once")).toBeTruthy();
      };
      await allow(ok, step({ reply: "Done.", done: true }));
      await act(async () => button("Ask again").click());
      await asks();
      await allow(
        ok,
        step({ approval: allowed }),
        { done: false, message: "No." },
        step({ reply: "Hm.", done: true }),
      );
      expect(host.textContent).not.toContain("Allowed without asking");
      await asks();
      await allow(ok, step({ reply: "Done.", done: true }));
      await act(async () => button("New chat").click());
      await asks();
    });

    it("does nothing more after Stop", async () => {
      let finish = (_: object) => {};
      const slow = new Promise((resolve) => (finish = resolve));
      post.mockResolvedValueOnce(step({ approval: allowed }));
      await act(async () => void (await send("Hold these")));
      post
        .mockResolvedValueOnce(ok)
        .mockResolvedValueOnce(step({ approval: allowed }))
        .mockReturnValueOnce(slow);
      await act(async () => button("Always allow in this chat").click());
      const calls = post.mock.calls.length;
      await act(async () => button("Stop").click());
      await act(async () => finish(ok));
      expect(post).toHaveBeenCalledTimes(calls);
      expect(host.textContent!.split("Done: Put On Hold").length - 1).toBe(2);
    });
  });
});
