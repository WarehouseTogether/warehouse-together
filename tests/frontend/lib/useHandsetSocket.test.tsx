import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const harness = vi.hoisted(() => ({
  pending: [] as ((v: any) => void)[],
  sockets: [] as any[],
}));
vi.mock("../../../gui/src/lib/api", () => ({
  getWhoAmI: () => new Promise((resolve) => harness.pending.push(resolve)),
}));
vi.mock(
  "../../../gui/node_modules/socket.io-client/build/esm-debug/index.js",
  () => ({
    io: () => {
      const socket = {
        connected: false,
        handlers: {} as Record<string, Function>,
        on: vi.fn((name: string, fn: Function) => {
          socket.handlers[name] = fn;
        }),
        emit: vi.fn(),
        connect: vi.fn(),
        disconnect: vi.fn(),
        removeAllListeners: vi.fn(),
      };
      harness.sockets.push(socket);
      return socket;
    },
  }),
);
import { useHandsetSocket } from "../../../gui/src/hooks/useHandsetSocket";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let result: ReturnType<typeof useHandsetSocket>;
let root: ReturnType<typeof createRoot>;
let container: HTMLDivElement;
let mounted: boolean;
function Probe({ port = 8081 }: { port?: number | null }) {
  result = useHandsetSocket(port);
  return null;
}
const user = { authenticated: true, user: { handset_token: "test-token" } };
const request = {
  request_id: "request-1",
  title: "Scan destination",
  type: "input",
};
beforeEach(() => {
  harness.pending = [];
  harness.sockets = [];
  container = document.createElement("div");
  root = createRoot(container);
  mounted = true;
});
afterEach(async () => {
  if (mounted) await act(async () => root.unmount());
  container.remove();
});
async function connect() {
  await act(async () => root.render(<Probe />));
  await act(async () => harness.pending[0](user));
  const socket = harness.sockets[0];
  await act(async () => {
    socket.connected = true;
    socket.handlers.connect();
  });
  return socket;
}
it("does not create a socket after unmount while authentication is pending", async () => {
  await act(async () => root.render(<Probe />));
  await act(async () => root.unmount());
  mounted = false;
  await act(async () => harness.pending[0](user));
  expect(harness.sockets).toHaveLength(0);
});
it("owns exactly one socket under StrictMode and disconnects it on cleanup", async () => {
  await act(async () =>
    root.render(
      <React.StrictMode>
        <Probe />
      </React.StrictMode>,
    ),
  );
  expect(harness.pending).toHaveLength(2);
  await act(async () => harness.pending.forEach((resolve) => resolve(user)));
  expect(harness.sockets).toHaveLength(1);
  expect(harness.sockets[0].connect).toHaveBeenCalledOnce();
  await act(async () => root.unmount());
  mounted = false;
  expect(harness.sockets[0].removeAllListeners).toHaveBeenCalledOnce();
  expect(harness.sockets[0].disconnect).toHaveBeenCalledOnce();
});
it("preserves a buffered prompt when connect is dispatched afterward", async () => {
  await act(async () => root.render(<Probe />));
  await act(async () => harness.pending[0](user));
  const socket = harness.sockets[0];
  await act(async () => {
    socket.handlers.input_request(request);
    socket.connected = true;
    socket.handlers.connect();
  });
  expect(result.state.currentRequest).toEqual(request);
  expect(result.state.connected).toBe(true);
});
it("sends a matching response once even when two taps occur in one frame", async () => {
  const socket = await connect();
  await act(async () => socket.handlers.input_request(request));
  await act(async () => {
    result.sendInput("SKU-1", "request-1");
    result.sendInput("SKU-1", "request-1");
  });
  expect(socket.emit).toHaveBeenCalledExactlyOnceWith("input_response", {
    input: "SKU-1",
    request_id: "request-1",
    option: false,
  });
  expect(result.state.currentRequest).toBeNull();
  await act(async () =>
    socket.handlers.input_request({ ...request, request_id: "request-2" }),
  );
  await act(async () => result.sendInput("SKU-2", "request-2", true));
  expect(socket.emit).toHaveBeenLastCalledWith("input_response", {
    input: "SKU-2",
    request_id: "request-2",
    option: true,
  });
});
it("restores a pending prompt after disconnect and supports a processing snapshot", async () => {
  const socket = await connect();
  await act(async () => socket.handlers.input_request(request));
  await act(async () => {
    socket.connected = false;
    socket.handlers.disconnect("transport close");
  });
  expect(result.state.currentRequest).toBeNull();
  await act(async () => {
    socket.connected = true;
    socket.handlers.connect();
    socket.handlers.title({ title: "Receiving" });
    socket.handlers.input_request(request);
  });
  expect(result.state.title).toBe("Receiving");
  await act(async () => socket.handlers.input_request());
  expect(result.state.currentRequest).toBeNull();
  await act(async () => result.sendInput("ignored"));
  expect(socket.emit).not.toHaveBeenCalled();
});
it("ignores stale authentication and old socket callbacks when reconnecting", async () => {
  const first = await connect();
  await act(async () => result.reconnect());
  expect(first.disconnect).toHaveBeenCalledOnce();
  await act(async () => result.reconnect());
  await act(async () => {
    harness.pending[2](user);
    harness.pending[1](user);
  });
  expect(harness.sockets).toHaveLength(2);
  const second = harness.sockets[1];
  await act(async () => {
    second.connected = true;
    second.handlers.connect();
    second.handlers.input_request(request);
    first.handlers.input_request({ ...request, title: "Old" });
    first.handlers.disconnect("transport close");
    first.handlers.title({ title: "Stale title" });
  });
  expect(result.state.currentRequest).toEqual(request);
  expect(result.state.connected).toBe(true);
  expect(result.state.title).not.toBe("Stale title");
});
it("waits for configured port before beginning authentication", async () => {
  await act(async () => root.render(<Probe port={null} />));
  expect(harness.pending).toHaveLength(0);
  await act(async () => root.render(<Probe port={8089} />));
  expect(harness.pending).toHaveLength(1);
});
it("shows server takeover as a disconnected state and disables input", async () => {
  const socket = await connect();
  await act(async () => socket.handlers.input_request(request));
  await act(async () => {
    socket.connected = false;
    socket.handlers.disconnect("io server disconnect");
  });
  expect(result.state.connected).toBe(false);
  expect(result.state.messages[0].message).toContain("another connection");
  expect(result.state.currentRequest).toBeNull();
});

it("rejects a stale control event after the next request has arrived", async () => {
  const socket = await connect();
  await act(async () =>
    socket.handlers.input_request({ ...request, request_id: "request-2" }),
  );
  await act(async () => result.sendInput("OLD", "request-1"));
  expect(socket.emit).not.toHaveBeenCalled();
  expect(result.state.currentRequest?.request_id).toBe("request-2");
});
