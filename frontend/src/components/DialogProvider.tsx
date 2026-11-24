import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { Button, cn } from "./ui";

export interface ConfirmOptions {
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}

export interface PromptOptions {
  title: string;
  description?: string;
  placeholder?: string;
  defaultValue?: string;
  confirmLabel?: string;
  cancelLabel?: string;
}

export type ToastTone = "info" | "success" | "warning" | "error";

export interface ToastAction {
  label: string;
  onClick: () => void;
}

export interface ToastInput {
  message: string;
  tone?: ToastTone;
  duration?: number;
  action?: ToastAction;
}

interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
  closing: boolean;
  action?: ToastAction;
}

interface DialogApi {
  confirm: (opts: ConfirmOptions) => Promise<boolean>;
  prompt: (opts: PromptOptions) => Promise<string | null>;
  toast: (msg: string | ToastInput) => void;
}

const DialogCtx = createContext<DialogApi | null>(null);

let supportsDisplayTransitionCache: boolean | undefined;
function canTransitionDisplay(): boolean {
  if (supportsDisplayTransitionCache !== undefined) return supportsDisplayTransitionCache;
  if (typeof window === "undefined" || !window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) {
    return false;
  }
  const probe = document.createElement("div");
  probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
  document.body.appendChild(probe);
  getComputedStyle(probe).display;
  probe.style.display = "none";
  supportsDisplayTransitionCache = getComputedStyle(probe).display === "block";
  probe.remove();
  return supportsDisplayTransitionCache;
}

function supportsTopLayerExit(): boolean {
  return typeof window !== "undefined" && !!window.CSS?.supports?.("overlay", "auto") && canTransitionDisplay();
}

function inferTone(message: string): ToastTone {
  if (/失败|出错|错误|无法|未连接|异常/.test(message)) return "error";
  if (/警告|冲突|超时|已用尽/.test(message)) return "warning";
  if (/^已(创建|还原|回退|保存|登记|分支|导入|删除|复制|更新|切换)/.test(message)) return "success";
  return "info";
}

type ModalRequest =
  | { kind: "confirm"; opts: ConfirmOptions; resolve: (v: boolean) => void }
  | { kind: "prompt"; opts: PromptOptions; resolve: (v: string | null) => void };

export function DialogProvider({ children }: { children: ReactNode }) {
  const [req, setReq] = useState<ModalRequest | null>(null);
  const [inputVal, setInputVal] = useState("");
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const cancelBtnRef = useRef<HTMLButtonElement>(null);
  const reqRef = useRef<ModalRequest | null>(null);
  const inputValRef = useRef("");
  const toastSeq = useRef(0);
  const timersRef = useRef<Map<number, number>>(new Map());
  const titleId = useId();
  reqRef.current = req;
  inputValRef.current = inputVal;

  const dismissToast = useCallback((id: number) => {
    const t = timersRef.current.get(id);
    if (t) {
      window.clearTimeout(t);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.map((x) => (x.id === id ? { ...x, closing: true } : x)));
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((x) => x.id !== id));
    }, 170);
  }, []);

  const toast = useCallback(
    (input: string | ToastInput) => {
      const normalized: ToastInput = typeof input === "string" ? { message: input } : input;
      const id = ++toastSeq.current;
      const tone = normalized.tone ?? inferTone(normalized.message);
      const duration = normalized.duration ?? (tone === "error" ? 6000 : 4200);
      setToasts((prev) => {
        const active = prev.filter((x) => !x.closing);
        const kept = active.length >= 3 ? prev.slice(prev.length - 2) : prev;
        return [...kept, { id, message: normalized.message, tone, closing: false, action: normalized.action }];
      });
      const timer = window.setTimeout(() => dismissToast(id), duration);
      timersRef.current.set(id, timer);
    },
    [dismissToast],
  );

  useEffect(() => {
    const map = timersRef.current;
    return () => {
      for (const id of map.values()) window.clearTimeout(id);
      map.clear();
    };
  }, []);

  const confirm = useCallback(
    (opts: ConfirmOptions) =>
      new Promise<boolean>((resolve) => {
        if (reqRef.current) {
          if (reqRef.current.kind === "confirm") reqRef.current.resolve(false);
          else reqRef.current.resolve(null);
        }
        setReq({ kind: "confirm", opts, resolve });
      }),
    [],
  );

  const prompt = useCallback(
    (opts: PromptOptions) =>
      new Promise<string | null>((resolve) => {
        if (reqRef.current) {
          if (reqRef.current.kind === "confirm") reqRef.current.resolve(false);
          else reqRef.current.resolve(null);
        }
        setInputVal(opts.defaultValue ?? "");
        setReq({ kind: "prompt", opts, resolve });
      }),
    [],
  );

  const closeAnimated = useCallback(async (returnValue = "") => {
    const el = dialogRef.current;
    if (!el || !el.open) return;
    if (!supportsTopLayerExit()) {
      el.setAttribute("data-closing", "");
      const animations = el.getAnimations?.({ subtree: true }) ?? [];
      if (animations.length > 0) {
        await Promise.race([
          Promise.allSettled(animations.map((a) => a.finished)),
          new Promise((r) => window.setTimeout(r, 300)),
        ]);
      }
      if (!el.hasAttribute("data-closing")) return;
      el.removeAttribute("data-closing");
    }
    el.close(returnValue);
  }, []);

  useEffect(() => {
    const el = dialogRef.current;
    if (!req || !el) return;
    el.returnValue = "";
    if (!el.open) el.showModal();
    requestAnimationFrame(() => {
      if (req.kind === "prompt") {
        inputRef.current?.focus();
        inputRef.current?.select();
      } else if (req.opts.danger) {
        // 破坏性操作默认聚焦安全按钮（取消）
        cancelBtnRef.current?.focus();
      }
    });
  }, [req]);

  // 兼容不支持 closedby="any" 的浏览器（按指针坐标判断点击在对话框外）
  useEffect(() => {
    const el = dialogRef.current;
    if (!el || "closedBy" in HTMLDialogElement.prototype) return;
    let pressedOutside = false;
    const outside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e)) void closeAnimated("");
    };
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
    };
  }, [closeAnimated]);

  const handleClose = () => {
    const el = dialogRef.current;
    const rv = el?.returnValue ?? "";
    if (el) el.returnValue = "";
    const cur = reqRef.current;
    setReq(null);
    if (!cur) return;
    if (cur.kind === "confirm") cur.resolve(rv === "ok");
    else cur.resolve(rv === "ok" ? inputValRef.current : null);
  };

  const api = useMemo<DialogApi>(() => ({ confirm, prompt, toast }), [confirm, prompt, toast]);

  return (
    <DialogCtx.Provider value={api}>
      {children}

      {/* 原生 Top-Layer 确认 / 输入对话框（零 role="dialog"/aria-modal 冗余声明） */}
      <dialog
        ref={dialogRef}
        aria-labelledby={titleId}
        {...({ closedby: "any" } as Record<string, string>)}
        onCancel={(e) => {
          if (!supportsTopLayerExit()) {
            e.preventDefault();
            void closeAnimated("");
          }
        }}
        onClose={handleClose}
        className="studio-dialog m-auto w-[min(430px,calc(100vw-32px))]"
      >
        {req && (
          <form
            method="dialog"
            onSubmit={(e) => {
              e.preventDefault();
              void closeAnimated("ok");
            }}
            className="overflow-hidden rounded-2xl border border-hairline-strong bg-panel p-5 text-fg shadow-pop"
          >
            <div className="flex items-start gap-3">
              {req.kind === "confirm" && req.opts.danger && (
                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-red-500/15 text-red-600 dark:text-red-400">
                  <AlertTriangle size={16} />
                </span>
              )}
              <div className="min-w-0 flex-1">
                <h2 id={titleId} className="font-display text-[15px] font-semibold leading-6 tracking-[-0.01em] text-fg">
                  {req.opts.title}
                </h2>
                {req.opts.description && (
                  <p className="mt-1.5 text-[13px] leading-[1.6] text-muted">{req.opts.description}</p>
                )}
              </div>
            </div>

            {req.kind === "prompt" && (
              <input
                ref={inputRef}
                type="text"
                value={inputVal}
                onChange={(e) => setInputVal(e.target.value)}
                placeholder={req.opts.placeholder}
                className="mt-3.5 h-9 w-full rounded-xl border border-hairline-strong bg-bg px-3 text-[13.5px] text-fg outline-none transition-[border-color,box-shadow] focus:border-mode/60 focus:ring-2 focus:ring-mode/15"
              />
            )}

            <div className="mt-5 flex items-center justify-end gap-2">
              <Button
                ref={cancelBtnRef}
                type="button"
                variant="ghost"
                onClick={() => void closeAnimated("")}
                autoFocus={req.kind === "confirm" && !!req.opts.danger}
              >
                {req.opts.cancelLabel ?? "取消"}
              </Button>
              <Button
                type="submit"
                variant={req.kind === "confirm" && req.opts.danger ? "danger" : "primary"}
                autoFocus={req.kind === "confirm" && !req.opts.danger}
              >
                {req.opts.confirmLabel ?? (req.kind === "confirm" && req.opts.danger ? "确认删除" : "确定")}
              </Button>
            </div>
          </form>
        )}
      </dialog>

      {/* 可堆叠语义 Toast 通知栈（底部居中，不遮挡操作区） */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="pointer-events-none fixed bottom-6 right-5 z-[95] flex max-w-[min(420px,calc(100vw-32px))] flex-col items-end gap-2"
        >
          {toasts.map((t) => {
            const Icon =
              t.tone === "success" ? CheckCircle2 : t.tone === "error" ? XCircle : t.tone === "warning" ? AlertTriangle : Info;
            const iconCls =
              t.tone === "success"
                ? "text-emerald-500"
                : t.tone === "error"
                  ? "text-red-500"
                  : t.tone === "warning"
                    ? "text-amber-500"
                    : "text-accent";
            return (
              <div
                key={t.id}
                className={cn(
                  "pointer-events-auto flex items-center gap-2.5 rounded-xl border border-hairline-strong bg-panel/95 px-3.5 py-2.5 text-[13px] text-fg shadow-pop backdrop-blur-xl",
                  t.closing ? "animate-toastOut" : "animate-toastIn",
                )}
              >
                <Icon size={15} className={cn("shrink-0", iconCls)} />
                <span className="min-w-0 flex-1 break-words leading-5">{t.message}</span>
                {t.action && (
                  <button
                    type="button"
                    onClick={() => {
                      t.action?.onClick();
                      dismissToast(t.id);
                    }}
                    className="shrink-0 rounded-md bg-hover px-2 py-0.5 text-[12px] font-medium text-fg transition-colors hover:bg-line"
                  >
                    {t.action.label}
                  </button>
                )}
                <button
                  type="button"
                  aria-label="关闭通知"
                  onClick={() => dismissToast(t.id)}
                  className="shrink-0 rounded-md p-0.5 text-subtle transition-colors hover:bg-hover hover:text-fg"
                >
                  <X size={13.5} />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </DialogCtx.Provider>
  );
}

export function useDialog(): DialogApi {
  const ctx = useContext(DialogCtx);
  if (!ctx) throw new Error("useDialog 必须在 DialogProvider 内使用");
  return ctx;
}
