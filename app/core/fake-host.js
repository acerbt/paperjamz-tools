// A host with no hardware: same calls and same limits as the native host, backed by simulated units.
// Used by tests and when the page runs outside the native window.
import { FakeUnit, UsbError } from "./fake-unit.js";

const toB64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 4096) s += String.fromCharCode(...u8.subarray(i, i + 4096)); return btoa(s); };
const IN_OK = new Set([2, 3, 5]);   // UPLOAD, GETSTATUS, GETSTATE
const OUT_OK = new Set([0, 4, 6]);  // DETACH, CLRSTATUS, ABORT. Never 1 (DNLOAD): the native host refuses it too.

class Refused extends Error { constructor(m) { super(m); this.name = "RefusedError"; } }

export function createFakeHost({ units = [new FakeUnit({ state: 0 })] } = {}) {
  const open = new Map();
  let next = 1;
  const get = (h) => { const t = open.get(h); if (!t) throw new UsbError("no such handle"); return t; };
  const methods = {
    "host.info": async () => ({ platform: "simulated", version: "0" }),
    "usb.list": async () => units.map(() => ({ vid: 0x1a88, pid: 0x000b, name: "Paper Jamz Pro guitar (simulated)" })),
    "usb.open": async ({ vid, pid }) => {
      if (vid !== 0x1a88) throw new UsbError("device not present");
      const t = await units[0].open();
      const handle = next++;
      open.set(handle, t);
      return { handle };
    },
    "usb.controlIn": async ({ handle, request, value, length }) => {
      if (!IN_OK.has(request)) throw new Refused(`request ${request} is not allowed`);
      if (length > 4096) throw new Refused("length above 4096");
      return toB64(await get(handle).controlIn(request, value, length));
    },
    "usb.controlOut": async ({ handle, request, value }) => {
      if (!OUT_OK.has(request)) throw new Refused(`request ${request} is not allowed`);
      await get(handle).controlOut(request, value);
      return null;
    },
    "usb.close": async ({ handle }) => { const t = open.get(handle); open.delete(handle); if (t) await t.close(); return null; },
  };
  return {
    units,
    async call(method, params = {}) {
      const fn = methods[method];
      if (!fn) throw new Refused(`unknown host call ${method}`);
      return fn(params);
    },
  };
}
