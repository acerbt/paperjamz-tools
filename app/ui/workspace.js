// The chart editor as its own keyboard workspace. While it is open, everything else on the page is inert (out of the tab order and out
// of the screen reader's reach), the workspace is the only thing that can be reached, and it is divided into panels:
//   F6 / Shift+F6   next / previous panel (the panel's name is read; focus is on the panel itself)
//   Alt+1 to Alt+9, Alt+0   go straight to panel 1 to 10
//   Tab / Shift+Tab   move between the controls of the current panel only, and wrap round inside it
//   Escape   back to the events list, where the editing keys work (`extra` can add keys that work anywhere in the workspace)
// Closing puts the page back and returns focus to the button that opened the workspace.

export const FOCUSABLE = 'button, input:not([type="hidden"]), select, textarea, a[href], [tabindex]:not([tabindex="-1"])';

// The controls Tab may visit inside a panel: not disabled, not inside anything hidden.
export function defaultFocusables(panel) {
  return [...panel.querySelectorAll(FOCUSABLE)].filter((el) => !el.disabled && !el.closest("[hidden]"));
}

export function createWorkspace({ root, panels, launcher, first, start = () => first, extra = () => false, doc = document, focusables = defaultFocusables, onOpen = () => {}, onClose = () => {} }) {
  let marks = [], opened = false;

  const indexOf = (el) => panels.findIndex((p) => p === el || (p.contains && p.contains(el)));
  const current = () => indexOf(doc.activeElement);

  // Everything on the page outside the workspace becomes inert: the siblings of the workspace and of each of its ancestors.
  function isolate() {
    const out = [];
    for (let n = root; n.parentElement; n = n.parentElement) {
      for (const sib of Array.from(n.parentElement.children)) if (sib !== n && !sib.inert) { sib.inert = true; out.push(sib); }
    }
    return out;
  }

  function focusPanel(i) {
    const p = panels[((i % panels.length) + panels.length) % panels.length];
    p.focus();
    p.scrollIntoView?.({ block: "nearest" });
    return p;
  }

  function onKey(e) {
    if (!opened) return false;
    if (extra(e)) { e.preventDefault?.(); return true; }
    const k = e.key, none = !e.ctrlKey && !e.metaKey;
    const stop = () => { e.preventDefault?.(); return true; };
    if (k === "F6" && none && !e.altKey) { stop(); focusPanel((current() < 0 ? 0 : current()) + (e.shiftKey ? -1 : 1)); return true; }
    if (e.altKey && none && !e.shiftKey && /^[0-9]$/.test(k)) {
      const n = k === "0" ? 10 : Number(k);
      if (n <= panels.length) { stop(); focusPanel(n - 1); return true; }
      return false;
    }
    if (k === "Escape" && none && !e.altKey) {
      if (doc.activeElement === first) return false;
      stop(); first.focus(); return true;
    }
    if (k === "Tab" && none && !e.altKey) {
      const i = current();
      if (i < 0) { stop(); focusPanel(0); return true; }
      const list = focusables(panels[i]), act = doc.activeElement, at = list.indexOf(act);
      if (!list.length) return stop();
      if (act === panels[i]) { stop(); (e.shiftKey ? list[list.length - 1] : list[0]).focus(); return true; }
      if (!e.shiftKey && at === list.length - 1) { stop(); list[0].focus(); return true; }
      if (e.shiftKey && at <= 0) { stop(); list[list.length - 1].focus(); return true; }
    }
    return false;
  }

  function open() {
    if (opened) return;
    opened = true;
    root.hidden = false;
    marks = isolate();
    doc.addEventListener("keydown", onKey);
    onOpen();
    start().focus();
  }

  function close() {
    if (!opened) return;
    opened = false;
    doc.removeEventListener("keydown", onKey);
    for (const m of marks) m.inert = false;
    marks = [];
    root.hidden = true;
    onClose();
    launcher.focus();
  }

  return { open, close, onKey, focusPanel, get isOpen() { return opened; } };
}
