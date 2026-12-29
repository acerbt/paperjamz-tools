// The page's side of the host contract (docs/APP.md): turns host calls into the Transport that core/dfu.js uses.
const fromB64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

export async function listUnits(host) {
  return host.call("usb.list", {});
}

// Opens the first unit with this vendor/product id. The host looks the unit up again on every open, because a unit
// re-enumerates after a mode change.
export async function openUnit(host, { vid, pid }) {
  const { handle } = await host.call("usb.open", { vid, pid });
  return {
    async controlIn(request, value, length) {
      return fromB64(await host.call("usb.controlIn", { handle, request, value, length }));
    },
    async controlOut(request, value = 0) {
      await host.call("usb.controlOut", { handle, request, value });
    },
    async close() {
      await host.call("usb.close", { handle });
    },
  };
}
