// The chart editor as its own keyboard workspace, laid out like a DAW: one main "arrange" view (the events list, where the editing
// keys work) and everything else in dialogs that a single key opens from it. While the workspace is open the rest of the page is
// inert (out of the tab order and out of the screen reader's reach). Each dialog is a native modal <dialog>: focus stays inside it,
// Escape closes it, and focus comes back to the arrange view.
//   In the arrange view: a letter opens its dialog (see `dialogs`), F1 shows the key list, Escape closes the editor.
//   Anywhere in the workspace: `extra` keys (F9 play/stop).
// Closing the editor restores the page and puts focus back on the button that opened it.

export function createWorkspace({ root, first, launcher, dialogs, help, extra = () => false, start = () => first, doc = document, onOpen = () => {}, onClose = () => {} }) {
  let marks = [], opened = false, current = null;
  const byKey = new Map(dialogs.map((d) => [d.key.toLowerCase(), d]));

  // Everything on the page outside the workspace becomes inert: the siblings of the workspace and of each of its ancestors.
  function isolate() {
    const out = [];
    for (let n = root; n.parentElement; n = n.parentElement) {
      for (const sib of Array.from(n.parentElement.children)) if (sib !== n && !sib.inert) { sib.inert = true; out.push(sib); }
    }
    return out;
  }

  function onDialogClosed() {
    current = null;
    first.focus();
  }

  // `focus`: the control to focus in the dialog (else the browser focuses its first control).
  function openDialog(el, focus = null) {
    if (current) return false;
    current = el;
    el.addEventListener?.("close", onDialogClosed, { once: true });
    if (el.showModal) el.showModal(); else el.open = true;
    focus?.focus();
    return true;
  }

  function closeDialog() {
    if (!current) return false;
    const el = current;
    if (el.close) el.close();                       // fires "close", which puts focus back
    else { el.open = false; onDialogClosed(); }
    return true;
  }

  const openKey = (key, focus) => {
    const d = byKey.get(String(key).toLowerCase());
    if (!d) return false;
    d.onOpen?.();
    return openDialog(d.el, focus ?? d.focus?.());
  };

  function onKey(e) {
    if (!opened) return false;
    if (extra(e)) { e.preventDefault?.(); return true; }
    if (current) return false;                       // the dialog's own Tab trap and Escape apply
    const k = e.key, plain = !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey;
    if (k === "F1" && !e.ctrlKey && !e.altKey) { e.preventDefault?.(); openDialog(help); return true; }
    if (doc.activeElement !== first) return false;   // letters are commands only in the arrange view, so typing elsewhere is safe
    if (plain && k === "Escape") { e.preventDefault?.(); close(); return true; }
    if (plain && k.length === 1 && byKey.has(k.toLowerCase())) { e.preventDefault?.(); return openKey(k); }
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
    closeDialog();
    opened = false;
    doc.removeEventListener("keydown", onKey);
    for (const m of marks) m.inert = false;
    marks = [];
    root.hidden = true;
    onClose();
    launcher.focus();
  }

  // Close buttons inside dialogs (data-close) work by click, so the mouse and a screen reader's "press" do the same as Escape.
  root.addEventListener?.("click", (e) => { if (e.target?.closest?.("[data-close]")) closeDialog(); });

  return { open, close, onKey, openDialog, openKey, closeDialog, get isOpen() { return opened; }, get dialogOpen() { return !!current; } };
}
