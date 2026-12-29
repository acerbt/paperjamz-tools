// Connects the page to the native host. In the native window messages go through the webview; anywhere else
// (a plain browser, for development) a simulated host with a pretend unit stands in.
import { createFakeHost } from "../core/fake-host.js";

function nativeHost() {
  const pending = new Map();
  let next = 1;
  window.external.receiveMessage((text) => {
    const m = JSON.parse(text);
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.error) p.reject(Object.assign(new Error(m.error.message), { name: m.error.name }));
    else p.resolve(m.result);
  });
  return {
    native: true,
    call(method, params = {}) {
      const id = next++;
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject });
        window.external.sendMessage(JSON.stringify({ id, method, params }));
      });
    },
  };
}

export function createHost() {
  if (typeof window !== "undefined" && window.external && typeof window.external.sendMessage === "function") return nativeHost();
  // Tests can supply their own simulated host (with its own pretend unit and write policy) before the page loads.
  if (globalThis.__pjSimulatedHost) return { native: false, ...globalThis.__pjSimulatedHost };
  return { native: false, ...createFakeHost() };
}
