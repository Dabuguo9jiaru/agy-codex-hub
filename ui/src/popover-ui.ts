import { t } from "./i18n.js";

export const FLOATING_OVERLAY_EVENT = "fg-overlay-open";
export const FLOATING_TIP_ID = "fg-floating-tip";

const FLOATING_TIP_ACTIONABLE_SELECTOR =
  "button, a[href], input, select, textarea, label, summary, [role='button'], [role='switch'], [role='tab'], [role='checkbox'], [role='radio'], [contenteditable]:not([contenteditable='false'])";

export const STEP_TIP_SELECTOR =
  ".signal-model-name, .prog-step-target, .md-file-pill, .foot-grid, .foot-ctx, .sb-prompt-quote";
export const STEP_TIP_TAP_SELECTOR =
  ".signal-model-name, .prog-step-target, .foot-grid, .foot-ctx, .sb-prompt-quote";

function escapeTipHtml(value: string): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function asElement(target: unknown): Element | null {
  if (!target || typeof target !== "object") return null;
  const cand = target as Element;
  return typeof cand.closest === "function" && typeof cand.getAttribute === "function" ? cand : null;
}

function isNodeLike(target: unknown): target is Node {
  if (!target || typeof target !== "object") return false;
  return "nodeType" in target || typeof (target as Node).contains === "function";
}

export function notifyFloatingOverlayOpen(
  owner: string,
  doc: Document | undefined = typeof document !== "undefined" ? document : undefined,
): void {
  if (!doc || typeof doc.dispatchEvent !== "function") return;
  try {
    if (typeof CustomEvent === "function") {
      doc.dispatchEvent(new CustomEvent(FLOATING_OVERLAY_EVENT, { detail: { owner } }));
    }
  } catch {
    // Ignore CustomEvent dispatch errors in minimal test shims.
  }
}

interface OverlayDismissalOpts {
  owner: string;
  doc: Document;
  signal: AbortSignal;
  isOpen: () => boolean;
  isInside: (target: EventTarget | null) => boolean;
  onDismiss: () => void;
  onPointerDown?: (event: PointerEvent) => void;
}

function bindOverlayDismissal(opts: OverlayDismissalOpts): void {
  const { owner, doc, signal, isOpen, isInside, onDismiss, onPointerDown } = opts;

  doc.addEventListener(
    "pointerdown",
    (event) => {
      onPointerDown?.(event as PointerEvent);
      if (!isOpen()) return;
      if (isInside(event.target)) return;
      onDismiss();
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "keydown",
    (event) => {
      if ((event as KeyboardEvent).key === "Escape" && isOpen()) {
        onDismiss();
        event.preventDefault();
        event.stopPropagation();
      }
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    FLOATING_OVERLAY_EVENT,
    (event) => {
      const other = (event as CustomEvent<{ owner?: string }>).detail?.owner;
      if (other !== owner && isOpen()) onDismiss();
    },
    { signal },
  );
}

export function renderHelpTip(text: string, extraClass = ""): string {
  const cls = extraClass ? `fg-help-tip ${extraClass}` : "fg-help-tip";
  return `<button type="button" class="${cls}" aria-label="${escapeTipHtml(t("helpTipAria"))}" aria-expanded="false" data-tip="${escapeTipHtml(text)}">?</button>`;
}

export const POPOVER_UI_CSS = `
.fg-help-tip {
  position: relative;
  display: inline-flex; align-items: center; justify-content: center;
  width: 15px; height: 15px; padding: 0; border-radius: 999px; flex: none;
  border: 1px solid var(--fg-border-strong);
  background: var(--fg-surface-2); color: var(--fg-subtle);
  font-family: inherit; font-size: 10px; font-weight: var(--fg-w-semibold); line-height: 1;
  appearance: none; -webkit-appearance: none;
  cursor: pointer; user-select: none; touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  transition: border-color 140ms ease, color 140ms ease, background 140ms ease;
}
.fg-help-tip::after {
  content: "";
  position: absolute;
  inset: -6px;
}
@media (hover: none), (pointer: coarse) {
  .fg-help-tip::after {
    inset: -8px;
  }
}
.fg-help-tip:focus-visible, .fg-help-tip.is-tip-open, .fg-help-tip:active {
  border-color: color-mix(in srgb, var(--fg-accent) 50%, var(--fg-border));
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface));
  outline: none;
}
@media (hover: hover) {
  .fg-help-tip:hover {
    border-color: color-mix(in srgb, var(--fg-accent) 50%, var(--fg-border));
    color: var(--fg-accent);
    background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface));
  }
}
#fg-floating-tip {
  position: fixed; left: 0; top: 0; z-index: 9999;
  max-width: min(280px, calc(100vw - 16px));
  max-height: min(60vh, 320px);
  overflow-y: auto; overscroll-behavior: contain;
  padding: 7px 10px; border-radius: 9px;
  background: color-mix(in srgb, var(--fg-text) 95%, #000);
  color: var(--fg-bg);
  font-family: var(--fg-sans); font-size: 11.5px; font-weight: var(--fg-w-regular);
  line-height: 1.5; white-space: pre-line; overflow-wrap: anywhere; text-align: left;
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.24);
  pointer-events: none; opacity: 0; transform: translateY(3px);
  transition: opacity 130ms ease, transform 130ms cubic-bezier(.22,1,.36,1);
}
#fg-floating-tip.is-visible {
  opacity: 1; transform: translateY(0);
}
#fg-floating-tip.is-visible.is-pinned {
  pointer-events: auto;
}
`;

export type FloatingTooltipFsmState = "idle" | "pending" | "preview" | "pinned";

export interface FloatingTooltipSnapshot {
  state: FloatingTooltipFsmState;
  anchor: Element | null;
  text: string;
}

export interface FloatingTooltipController {
  hide: () => void;
  reconcile: () => void;
  dispose: () => void;
  getState: () => FloatingTooltipSnapshot;
}

interface FloatingTipMatch {
  el: Element;
  text: string;
  kind: "info" | "action";
  immediate: boolean;
  stopProp: boolean;
}

export function createFloatingTooltipController(
  doc: Document | undefined = typeof document !== "undefined" ? document : undefined,
  win: Window | undefined = typeof window !== "undefined" ? window : undefined,
): FloatingTooltipController {
  const noop: FloatingTooltipController = {
    hide: () => {},
    reconcile: () => {},
    dispose: () => {},
    getState: () => ({ state: "idle", anchor: null, text: "" }),
  };
  if (!doc || !win) return noop;

  const ac = new AbortController();
  const { signal } = ac;

  let tipEl: HTMLDivElement | null = null;
  let state: FloatingTooltipFsmState = "idle";
  let activeAnchor: Element | null = null;
  let activeKind: "info" | "action" | null = null;
  let activeText = "";
  let addedDescribedByAnchor: Element | null = null;
  let showTimer: ReturnType<typeof setTimeout> | null = null;
  let detachObserver: MutationObserver | null = null;
  let lastPointerType = "";

  const clearTimer = (): void => {
    if (showTimer !== null) {
      win.clearTimeout(showTimer);
      showTimer = null;
    }
  };

  const stopObserver = (): void => {
    if (detachObserver) {
      try {
        detachObserver.disconnect();
      } catch {
        // Ignore observer cleanup errors.
      }
      detachObserver = null;
    }
  };

  const ensureEl = (): HTMLDivElement => {
    if (!tipEl || !tipEl.isConnected) {
      tipEl = doc.getElementById(FLOATING_TIP_ID) as HTMLDivElement | null;
      if (!tipEl) {
        tipEl = doc.createElement("div");
        tipEl.id = FLOATING_TIP_ID;
        tipEl.setAttribute("role", "tooltip");
        tipEl.setAttribute("aria-hidden", "true");
        doc.body.append(tipEl);
      }
    }
    return tipEl;
  };

  const setAnchorState = (anchor: Element, open: boolean): void => {
    anchor.classList?.toggle("is-tip-open", open);
    if (anchor.hasAttribute("aria-expanded")) {
      anchor.setAttribute("aria-expanded", open ? "true" : "false");
    }
    const current = (anchor.getAttribute("aria-describedby") || "").trim();
    const tokens = current ? current.split(/\s+/).filter(Boolean) : [];
    if (open) {
      if (addedDescribedByAnchor === anchor) {
        if (!tokens.includes(FLOATING_TIP_ID)) {
          tokens.push(FLOATING_TIP_ID);
          anchor.setAttribute("aria-describedby", tokens.join(" "));
        }
      } else if (!tokens.includes(FLOATING_TIP_ID)) {
        tokens.push(FLOATING_TIP_ID);
        anchor.setAttribute("aria-describedby", tokens.join(" "));
        addedDescribedByAnchor = anchor;
      } else {
        addedDescribedByAnchor = null;
      }
    } else if (addedDescribedByAnchor === anchor) {
      const next = tokens.filter((tok) => tok !== FLOATING_TIP_ID);
      if (next.length > 0) anchor.setAttribute("aria-describedby", next.join(" "));
      else anchor.removeAttribute("aria-describedby");
      addedDescribedByAnchor = null;
    }
  };

  const hide = (): void => {
    clearTimer();
    stopObserver();
    if (activeAnchor) setAnchorState(activeAnchor, false);
    state = "idle";
    activeAnchor = null;
    activeKind = null;
    activeText = "";
    if (tipEl) {
      tipEl.classList.remove("is-visible", "is-pinned");
      tipEl.setAttribute("aria-hidden", "true");
    }
  };

  const reconcile = (): void => {
    if (activeAnchor && !activeAnchor.isConnected) hide();
  };

  const startObserver = (): void => {
    stopObserver();
    if (typeof MutationObserver === "undefined" || !doc.body) return;
    try {
      detachObserver = new MutationObserver(() => reconcile());
      detachObserver.observe(doc.body, { childList: true, subtree: true });
    } catch {
      detachObserver = null;
    }
  };

  const positionAndShow = (anchor: Element, text: string, pinned: boolean): void => {
    const el = ensureEl();
    el.textContent = text;
    el.classList.remove("is-visible");
    el.classList.toggle("is-pinned", pinned);
    el.setAttribute("aria-hidden", "false");
    el.style.left = "0px";
    el.style.top = "0px";

    const anchorRect = anchor.getBoundingClientRect();
    const tipRect = el.getBoundingClientRect();
    const pad = 8;
    const vw = win.innerWidth || doc.documentElement?.clientWidth || 420;
    const vh = win.innerHeight || doc.documentElement?.clientHeight || 800;

    let left = anchorRect.left + anchorRect.width / 2 - tipRect.width / 2;
    left = Math.max(pad, Math.min(Math.max(pad, vw - tipRect.width - pad), left));

    let top = anchorRect.top - tipRect.height - 8;
    if (top < pad) {
      top = Math.min(Math.max(pad, vh - tipRect.height - pad), anchorRect.bottom + 8);
    }

    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(Math.max(pad, top))}px`;
    el.classList.add("is-visible");
  };

  const showNow = (anchor: Element, text: string, kind: "info" | "action", nextState: "preview" | "pinned"): void => {
    clearTimer();
    if (activeAnchor && activeAnchor !== anchor) setAnchorState(activeAnchor, false);
    notifyFloatingOverlayOpen("floating-tip", doc);
    activeAnchor = anchor;
    activeKind = kind;
    activeText = text;
    state = nextState;
    positionAndShow(anchor, text, nextState === "pinned");
    setAnchorState(anchor, true);
    startObserver();
  };

  const isTouchLike = (): boolean => {
    if (lastPointerType === "touch") return true;
    if (lastPointerType) return false;
    try {
      return Boolean(win.matchMedia?.("(hover: none)").matches);
    } catch {
      return false;
    }
  };

  const resolveTarget = (rawTarget: unknown, mode: "hover" | "focus" | "click"): FloatingTipMatch | null => {
    const el = asElement(rawTarget);
    if (!el) return null;

    const dataTipEl = el.closest("[data-tip]");
    if (dataTipEl) {
      const text = (dataTipEl.getAttribute("data-tip") || "").trim();
      if (text) return { el: dataTipEl, text, kind: "info", immediate: true, stopProp: true };
    }

    const optTipEl = el.closest("[data-opt-tip]");
    if (optTipEl) {
      const text = (optTipEl.getAttribute("data-opt-tip") || "").trim();
      if (text) {
        const isAction = Boolean(
          el.closest(FLOATING_TIP_ACTIONABLE_SELECTOR) || optTipEl.closest(FLOATING_TIP_ACTIONABLE_SELECTOR),
        );
        return { el: optTipEl, text, kind: isAction ? "action" : "info", immediate: false, stopProp: !isAction };
      }
    }

    if (mode === "click" && isTouchLike()) {
      if (el.closest(FLOATING_TIP_ACTIONABLE_SELECTOR)) return null;
      const titleEl = el.closest("[title]");
      if (!titleEl) return null;
      if (titleEl.closest(FLOATING_TIP_ACTIONABLE_SELECTOR)) return null;
      if (titleEl.closest("[data-step-tip], .chart-col")) return null;
      const text = (titleEl.getAttribute("title") || "").trim();
      if (text) return { el: titleEl, text, kind: "info", immediate: true, stopProp: false };
    }

    return null;
  };

  bindOverlayDismissal({
    owner: "floating-tip",
    doc,
    signal,
    isOpen: () => state !== "idle",
    isInside: (target) => {
      const node = isNodeLike(target) ? target : null;
      if (!node) return false;
      if (tipEl && tipEl.contains(node)) return true;
      if (activeAnchor && activeAnchor.contains(node)) return activeKind !== "action";
      return false;
    },
    onPointerDown: (event) => {
      lastPointerType = event.pointerType || "";
    },
    onDismiss: hide,
  });

  doc.addEventListener(
    "pointerover",
    (e) => {
      if ((e as PointerEvent).pointerType === "touch") return;
      if (state === "pinned") return;
      const match = resolveTarget(e.target, "hover");
      if (!match) {
        if (state === "pending" || state === "preview") hide();
        return;
      }
      if (match.el === activeAnchor && (state === "pending" || state === "preview")) return;
      clearTimer();
      if (activeAnchor && activeAnchor !== match.el) {
        setAnchorState(activeAnchor, false);
        if (tipEl) {
          tipEl.classList.remove("is-visible", "is-pinned");
          tipEl.setAttribute("aria-hidden", "true");
        }
      }
      activeAnchor = match.el;
      activeKind = match.kind;
      activeText = match.text;
      if (match.immediate) {
        showNow(match.el, match.text, match.kind, "preview");
      } else {
        state = "pending";
        startObserver();
        const scheduledAnchor = match.el;
        const scheduledText = match.text;
        const scheduledKind = match.kind;
        showTimer = win.setTimeout(() => {
          showTimer = null;
          if (signal.aborted) return;
          if (state === "pending" && activeAnchor === scheduledAnchor) {
            if (scheduledAnchor.isConnected) showNow(scheduledAnchor, scheduledText, scheduledKind, "preview");
            else hide();
          }
        }, 90);
      }
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "pointerout",
    (e) => {
      if ((e as PointerEvent).pointerType === "touch") return;
      if (state === "idle" || state === "pinned" || !activeAnchor) return;
      const rel = (e as PointerEvent).relatedTarget;
      if (isNodeLike(rel) && activeAnchor.contains(rel)) return;
      const relMatch = resolveTarget(rel, "hover");
      if (relMatch && relMatch.el === activeAnchor) return;
      hide();
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "click",
    (e) => {
      const targetNode = isNodeLike(e.target) ? e.target : null;
      if (tipEl && targetNode && tipEl.contains(targetNode)) return;
      const match = resolveTarget(e.target, "click");
      if (!match) {
        if (state !== "idle") hide();
        return;
      }
      if (match.kind === "action") {
        if (state !== "idle") hide();
        return;
      }
      if (match.stopProp) {
        e.preventDefault();
        e.stopPropagation();
      }
      if (state === "pinned" && activeAnchor === match.el) hide();
      else showNow(match.el, match.text, "info", "pinned");
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "focusin",
    (e) => {
      if (state === "pinned") return;
      const el = asElement(e.target);
      if (!el || typeof el.matches !== "function" || !el.matches(":focus-visible")) return;
      const match = resolveTarget(el, "focus");
      if (match) showNow(match.el, match.text, match.kind, "preview");
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "focusout",
    (e) => {
      if (state === "preview" || state === "pending") {
        hide();
        return;
      }
      if (state === "pinned") {
        const rel = (e as FocusEvent).relatedTarget;
        if (isNodeLike(rel) && !(activeAnchor && activeAnchor.contains(rel)) && !(tipEl && tipEl.contains(rel))) {
          hide();
        }
      }
    },
    { capture: true, signal },
  );

  doc.addEventListener(
    "scroll",
    (e) => {
      if (state === "idle") return;
      const targetNode = isNodeLike(e.target) ? e.target : null;
      if (tipEl && targetNode && tipEl.contains(targetNode)) return;
      hide();
    },
    { capture: true, signal },
  );

  win.addEventListener("resize", () => hide(), { signal });
  win.addEventListener("blur", () => hide(), { signal });

  return {
    hide,
    reconcile,
    dispose: () => {
      hide();
      ac.abort();
    },
    getState: () => ({ state, anchor: activeAnchor, text: activeText }),
  };
}

let installedFloatingTipCtrl: FloatingTooltipController | null = null;

export function disposeFloatingTooltips(): void {
  const gWin =
    typeof window !== "undefined"
      ? (window as unknown as { __FG_FLOATING_TIP_CTRL__?: FloatingTooltipController })
      : null;
  if (installedFloatingTipCtrl) {
    try {
      installedFloatingTipCtrl.dispose();
    } catch {
      // Ignore cleanup errors.
    }
    if (gWin && gWin.__FG_FLOATING_TIP_CTRL__ === installedFloatingTipCtrl) {
      delete gWin.__FG_FLOATING_TIP_CTRL__;
    }
    installedFloatingTipCtrl = null;
  }
}

export function installFloatingTooltips(): void {
  if (typeof document === "undefined" || typeof window === "undefined") return;
  if (installedFloatingTipCtrl) return;
  const gWin = window as unknown as { __FG_FLOATING_TIP_CTRL__?: FloatingTooltipController };
  if (gWin.__FG_FLOATING_TIP_CTRL__) {
    try {
      gWin.__FG_FLOATING_TIP_CTRL__.dispose();
    } catch {
      // Ignore previous-bundle cleanup errors on hot reload.
    }
  }
  const ctrl = createFloatingTooltipController(document, window);
  installedFloatingTipCtrl = ctrl;
  gWin.__FG_FLOATING_TIP_CTRL__ = ctrl;
}

export interface StepTipControllerOpts {
  root: Element;
  doc?: Document;
  win?: Window;
  signal?: AbortSignal;
  copyIconHtml: string;
  getCopyLabel: () => string;
  onCopy: (text: string, copyBtn: HTMLButtonElement) => void | Promise<void>;
}

export interface StepTipController {
  refresh: () => void;
  hide: () => void;
  dispose: () => void;
  getState: () => { open: boolean; pinned: boolean; anchor: Element | null; text: string };
}

export function createStepTipController(opts: StepTipControllerOpts): StepTipController {
  const doc = opts.doc ?? (typeof document !== "undefined" ? document : undefined);
  const win = opts.win ?? (typeof window !== "undefined" ? window : undefined);
  const noop: StepTipController = {
    refresh: () => {},
    hide: () => {},
    dispose: () => {},
    getState: () => ({ open: false, pinned: false, anchor: null, text: "" }),
  };
  if (!doc || !win || !opts.root) return noop;

  const ac = new AbortController();
  const { signal } = ac;
  if (opts.signal) {
    if (opts.signal.aborted) return noop;
    opts.signal.addEventListener("abort", () => dispose(), { once: true });
  }

  doc.getElementById("sb-step-tip")?.remove?.();
  const stepTipEl = doc.createElement("div");
  stepTipEl.id = "sb-step-tip";
  stepTipEl.innerHTML = `<button type="button" class="btn btn-subtle">${opts.copyIconHtml}<span></span></button><div id="sb-step-tip-text"></div>`;
  doc.body.append(stepTipEl);

  const stepTipTextEl = stepTipEl.querySelector<HTMLDivElement>("#sb-step-tip-text")!;
  const stepTipCopyBtn = stepTipEl.querySelector<HTMLButtonElement>("button")!;

  let tipAnchor: HTMLElement | null = null;
  let stepTipPinned = false;
  let tipOpenTimer: ReturnType<typeof setTimeout> | null = null;
  let tipCloseTimer: ReturnType<typeof setTimeout> | null = null;

  const clearTimers = (): void => {
    if (tipOpenTimer !== null) {
      win.clearTimeout(tipOpenTimer);
      tipOpenTimer = null;
    }
    if (tipCloseTimer !== null) {
      win.clearTimeout(tipCloseTimer);
      tipCloseTimer = null;
    }
  };

  const getStepTipDetail = (anchor: HTMLElement): string => {
    const label = anchor.textContent?.trim() || "";
    const detail = (anchor.getAttribute("data-step-tip") || anchor.dataset?.stepTip || "").trim() || label;
    const clampedChild = typeof anchor.querySelector === "function" ? anchor.querySelector<HTMLElement>(".sb-prompt-text") : null;
    const isOverflowing =
      (anchor.scrollWidth || 0) > (anchor.clientWidth || 0) ||
      (anchor.scrollHeight || 0) > (anchor.clientHeight || 0) ||
      Boolean(
        clampedChild &&
          ((clampedChild.scrollWidth || 0) > (clampedChild.clientWidth || 0) ||
            (clampedChild.scrollHeight || 0) > (clampedChild.clientHeight || 0)),
      );
    return detail !== label || isOverflowing ? detail : "";
  };

  const hide = (): void => {
    clearTimers();
    tipAnchor = null;
    stepTipPinned = false;
    stepTipEl.removeAttribute("data-open");
  };

  const positionStepTip = (anchor: HTMLElement): void => {
    const rect = anchor.getBoundingClientRect();
    const width = stepTipEl.offsetWidth || 0;
    const height = stepTipEl.offsetHeight || 0;
    const vw = win.innerWidth || doc.documentElement?.clientWidth || 420;
    const vh = win.innerHeight || doc.documentElement?.clientHeight || 800;
    const left = Math.max(12, Math.min(rect.left, vw - width - 12));
    const below = rect.bottom + 6;
    const top = below + height <= vh - 12 ? below : rect.top - height - 6;
    stepTipEl.style.left = `${left}px`;
    stepTipEl.style.top = `${Math.max(12, Math.min(top, vh - height - 12))}px`;
  };

  const refresh = (): void => {
    if (!tipAnchor) return;
    if (!tipAnchor.isConnected) {
      const oldId = tipAnchor.id || "";
      const oldKey = tipAnchor.getAttribute("data-step-key") || tipAnchor.dataset?.stepKey || "";
      if (!oldId && !oldKey) {
        hide();
        return;
      }
      const matches = Array.from(opts.root.querySelectorAll<HTMLElement>(STEP_TIP_SELECTOR)).filter((anchor) => {
        const key = anchor.getAttribute("data-step-key") || anchor.dataset?.stepKey || "";
        return oldKey ? key === oldKey : Boolean(oldId) && anchor.id === oldId;
      });
      tipAnchor = matches.length === 1 ? matches[0] : null;
    }
    if (!tipAnchor || !getStepTipDetail(tipAnchor)) {
      hide();
    } else if (stepTipEl.hasAttribute("data-open")) {
      const detail = getStepTipDetail(tipAnchor);
      if (stepTipTextEl.textContent !== detail) stepTipTextEl.textContent = detail;
      positionStepTip(tipAnchor);
    }
  };

  const queueClose = (): void => {
    if (stepTipPinned) return;
    clearTimers();
    tipCloseTimer = win.setTimeout(() => {
      tipCloseTimer = null;
      if (!signal.aborted && !stepTipPinned) hide();
    }, 130);
  };

  const openForAnchor = (anchor: HTMLElement, delayMs: number, pinned = false): void => {
    if (!getStepTipDetail(anchor)) return;
    if (tipCloseTimer !== null) {
      win.clearTimeout(tipCloseTimer);
      tipCloseTimer = null;
    }
    if (tipAnchor === anchor && stepTipEl.hasAttribute("data-open")) {
      if (pinned) stepTipPinned = true;
      return;
    }
    hide();
    tipAnchor = anchor;
    stepTipPinned = pinned;
    const show = (): void => {
      if (signal.aborted || !tipAnchor) return;
      if (!tipAnchor.isConnected) {
        hide();
        return;
      }
      const detail = getStepTipDetail(tipAnchor);
      if (!detail) {
        hide();
        return;
      }
      notifyFloatingOverlayOpen("step-tip", doc);
      stepTipTextEl.textContent = detail;
      if (stepTipCopyBtn.lastElementChild) {
        stepTipCopyBtn.lastElementChild.textContent = opts.getCopyLabel();
      }
      positionStepTip(tipAnchor);
      stepTipEl.setAttribute("data-open", "");
    };
    if (delayMs <= 0) {
      show();
    } else {
      tipOpenTimer = win.setTimeout(() => {
        tipOpenTimer = null;
        show();
      }, delayMs);
    }
  };

  bindOverlayDismissal({
    owner: "step-tip",
    doc,
    signal,
    isOpen: () => Boolean(tipAnchor || stepTipEl.hasAttribute("data-open")),
    isInside: (target) => {
      const node = isNodeLike(target) ? target : null;
      return Boolean(node && (stepTipEl.contains(node) || (tipAnchor && tipAnchor.contains(node))));
    },
    onDismiss: hide,
  });

  opts.root.addEventListener(
    "pointerover",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch" || stepTipPinned) return;
      const el = asElement(event.target);
      const anchor = el ? (el.closest(STEP_TIP_SELECTOR) as HTMLElement | null) : null;
      if (anchor) openForAnchor(anchor, 180, false);
    },
    { signal },
  );

  opts.root.addEventListener(
    "focusin",
    (event) => {
      if (stepTipPinned) return;
      const el = asElement(event.target);
      const anchor = el ? (el.closest(STEP_TIP_SELECTOR) as HTMLElement | null) : null;
      if (anchor && typeof anchor.matches === "function" && anchor.matches(":focus-visible")) {
        openForAnchor(anchor, 80, false);
      }
    },
    { signal },
  );

  opts.root.addEventListener(
    "focusout",
    (event) => {
      if (!tipAnchor) return;
      const rel = (event as FocusEvent).relatedTarget;
      if (isNodeLike(rel) && (stepTipEl.contains(rel) || tipAnchor.contains(rel))) return;
      if (stepTipPinned) {
        if (isNodeLike(rel)) hide();
        return;
      }
      queueClose();
    },
    { signal },
  );

  opts.root.addEventListener(
    "pointerout",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch" || stepTipPinned) return;
      if (!tipAnchor) return;
      const el = asElement(event.target);
      const anchor = el ? el.closest(STEP_TIP_SELECTOR) : null;
      if (!anchor || (anchor !== tipAnchor && anchor.isConnected)) return;
      const rel = (event as PointerEvent).relatedTarget;
      if (isNodeLike(rel) && (anchor.contains(rel) || stepTipEl.contains(rel))) return;
      if (typeof tipAnchor.matches === "function" && tipAnchor.matches(":hover")) return;
      queueClose();
    },
    { signal },
  );

  opts.root.addEventListener(
    "click",
    (event) => {
      const el = asElement(event.target);
      const anchor = el ? (el.closest(STEP_TIP_TAP_SELECTOR) as HTMLElement | null) : null;
      if (!anchor || !getStepTipDetail(anchor)) return;
      if (stepTipPinned && tipAnchor === anchor && stepTipEl.hasAttribute("data-open")) {
        hide();
      } else {
        openForAnchor(anchor, 0, true);
      }
    },
    { signal },
  );

  stepTipEl.addEventListener(
    "pointerenter",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch") return;
      if (tipCloseTimer !== null) {
        win.clearTimeout(tipCloseTimer);
        tipCloseTimer = null;
      }
    },
    { signal },
  );

  stepTipEl.addEventListener(
    "pointerleave",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch" || stepTipPinned) return;
      queueClose();
    },
    { signal },
  );

  stepTipCopyBtn.addEventListener(
    "click",
    () => {
      void opts.onCopy(stepTipTextEl.textContent || "", stepTipCopyBtn);
    },
    { signal },
  );

  doc.addEventListener(
    "scroll",
    (event) => {
      if (!tipAnchor && !stepTipEl.hasAttribute("data-open")) return;
      const node = isNodeLike(event.target) ? event.target : null;
      if (!node || !stepTipEl.contains(node)) hide();
    },
    { capture: true, signal },
  );

  win.addEventListener("resize", () => hide(), { signal });

  function dispose(): void {
    hide();
    ac.abort();
    stepTipEl.remove?.();
  }

  return {
    refresh,
    hide,
    dispose,
    getState: () => ({
      open: stepTipEl.hasAttribute("data-open"),
      pinned: stepTipPinned,
      anchor: tipAnchor,
      text: stepTipTextEl.textContent || "",
    }),
  };
}

export interface ChartTooltipController {
  close: () => void;
  reconcile: () => void;
  dispose: () => void;
  getState: () => { activeCol: Element | null; pinned: boolean };
}

export function createChartTooltipController(
  root: Element | null | undefined,
  doc: Document | undefined = typeof document !== "undefined" ? document : undefined,
): ChartTooltipController {
  const noop: ChartTooltipController = {
    close: () => {},
    reconcile: () => {},
    dispose: () => {},
    getState: () => ({ activeCol: null, pinned: false }),
  };
  if (!root || !doc) return noop;

  const ac = new AbortController();
  const { signal } = ac;
  let activeCol: Element | null = null;
  let pinned = false;

  const clearColAttrs = (col: Element): void => {
    col.classList?.remove("is-tip-open");
    if (col.hasAttribute("aria-expanded")) col.setAttribute("aria-expanded", "false");
  };

  const close = (): void => {
    if (activeCol) clearColAttrs(activeCol);
    activeCol = null;
    pinned = false;
  };

  const open = (col: Element, nextPinned: boolean): void => {
    if (activeCol && activeCol !== col) clearColAttrs(activeCol);
    notifyFloatingOverlayOpen("chart-tip", doc);
    activeCol = col;
    pinned = nextPinned;
    col.classList?.add("is-tip-open");
    if (col.hasAttribute("aria-expanded")) col.setAttribute("aria-expanded", "true");
  };

  const reconcile = (): void => {
    if (activeCol && !activeCol.isConnected) close();
  };

  bindOverlayDismissal({
    owner: "chart-tip",
    doc,
    signal,
    isOpen: () => Boolean(activeCol),
    isInside: (target) => Boolean(activeCol && isNodeLike(target) && activeCol.contains(target)),
    onDismiss: close,
  });

  root.addEventListener(
    "pointerover",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch" || pinned) return;
      const el = asElement(event.target);
      const col = el ? el.closest(".chart-col") : null;
      if (col) {
        if (activeCol !== col) open(col, false);
      } else if (activeCol) {
        close();
      }
    },
    { signal },
  );

  root.addEventListener(
    "pointerout",
    (event) => {
      if ((event as PointerEvent).pointerType === "touch" || pinned || !activeCol) return;
      const rel = (event as PointerEvent).relatedTarget;
      if (isNodeLike(rel) && activeCol.contains(rel)) return;
      const el = asElement(event.target);
      const col = el ? el.closest(".chart-col") : null;
      if (col && col === activeCol) close();
    },
    { signal },
  );

  root.addEventListener(
    "focusin",
    (event) => {
      if (pinned) return;
      const el = asElement(event.target);
      const col = el ? el.closest(".chart-col") : null;
      if (col && typeof col.matches === "function" && col.matches(":focus-visible")) {
        open(col, false);
      }
    },
    { signal },
  );

  root.addEventListener(
    "focusout",
    (event) => {
      if (!activeCol) return;
      if (!pinned) {
        close();
        return;
      }
      const rel = (event as FocusEvent).relatedTarget;
      if (isNodeLike(rel) && !activeCol.contains(rel)) close();
    },
    { signal },
  );

  root.addEventListener(
    "keydown",
    (event) => {
      const key = (event as KeyboardEvent).key;
      if (key !== "Enter" && key !== " ") return;
      const el = asElement(event.target);
      const col = el ? el.closest(".chart-col") : null;
      if (!col) return;
      event.preventDefault();
      if (pinned && activeCol === col) close();
      else open(col, true);
    },
    { signal },
  );

  root.addEventListener(
    "click",
    (event) => {
      const el = asElement(event.target);
      const col = el ? el.closest(".chart-col") : null;
      if (!col) return;
      if (pinned && activeCol === col) close();
      else open(col, true);
    },
    { signal },
  );

  return {
    close,
    reconcile,
    dispose: () => {
      close();
      ac.abort();
    },
    getState: () => ({ activeCol, pinned }),
  };
}
