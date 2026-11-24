import { createContext, forwardRef, useContext, useEffect, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, type LucideIcon } from "lucide-react";

export function cn(...xs: (string | false | null | undefined)[]): string {
  return xs.filter(Boolean).join(" ");
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "outline";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-fg text-bg hover:bg-fg/90 shadow-sm",
  secondary: "bg-hover text-fg hover:bg-line/80",
  ghost: "text-muted hover:bg-hover/85 hover:text-fg",
  outline: "border border-hairline-strong bg-panel text-fg shadow-pill hover:bg-hover/80",
  danger: "bg-red-600 text-white hover:bg-red-700 shadow-sm",
};

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" | "icon" }
>(function Button({ variant = "secondary", size = "md", className, ...rest }, ref) {
  return (
    <button
      ref={ref}
      type="button"
      {...rest}
      className={cn(
        "inline-flex shrink-0 select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-[color,background-color,border-color,box-shadow,transform] duration-150 ease-out active:scale-[0.97]",
        "disabled:pointer-events-none disabled:opacity-40",
        size === "sm" && "h-7 px-2.5 text-[12.5px]",
        size === "md" && "h-8 px-3 text-[13px]",
        size === "icon" && "h-8 w-8 text-sm",
        VARIANTS[variant],
        className,
      )}
    />
  );
});

/** 只有图标的按钮，悬停或键盘聚焦时显示提示（可带快捷键） */
export function IconButton({
  icon: Icon, label, kbd, onClick, active, size = 17, className, tipSide = "bottom", tipAlign = "center", disabled, children,
}: {
  icon: LucideIcon;
  label: string;
  kbd?: string;
  onClick?: () => void;
  active?: boolean;
  size?: number;
  className?: string;
  tipSide?: "bottom" | "top";
  tipAlign?: "center" | "left" | "right";
  disabled?: boolean;
  children?: ReactNode;
}) {
  return (
    <span className="group/tip relative inline-flex">
      <button
        type="button"
        aria-label={label}
        onClick={onClick}
        disabled={disabled}
        className={cn(
          "inline-flex h-8 min-w-8 items-center justify-center gap-1 rounded-lg px-1.5 transition-[color,background-color,transform] duration-150 ease-out active:scale-[0.94] disabled:opacity-40",
          active ? "bg-hover text-fg shadow-pill" : "text-muted hover:bg-hover/85 hover:text-fg",
          className,
        )}
      >
        <Icon size={size} strokeWidth={1.75} />
        {children}
      </button>
      <Tip side={tipSide} align={tipAlign}>
        {label}
        {kbd && <span className="ml-1.5 text-bg/60">{kbd}</span>}
      </Tip>
    </span>
  );
}

/** 纯 CSS 悬停/聚焦提示：父元素需带 group/tip 和 relative */
export function Tip({ children, side = "bottom", align = "center" }: { children: ReactNode; side?: "bottom" | "top"; align?: "center" | "left" | "right" }) {
  return (
    <span
      role="tooltip"
      className={cn(
        "pointer-events-none absolute z-[70] whitespace-nowrap rounded-md bg-fg px-2 py-1 text-[11.5px] font-medium text-bg opacity-0 shadow-pop",
        "transition-opacity duration-100 group-hover/tip:opacity-100 group-hover/tip:delay-500 group-focus-within/tip:opacity-100 group-focus-within/tip:delay-300",
        side === "bottom" ? "top-full mt-1.5" : "bottom-full mb-1.5",
        align === "center" && "left-1/2 -translate-x-1/2",
        align === "left" && "left-0",
        align === "right" && "right-0",
      )}
    >
      {children}
    </span>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function Badge({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-[3px] text-[11px] font-medium leading-none",
        className ?? "bg-hover text-muted",
      )}
    >
      {children}
    </span>
  );
}

/** 平滑高度展开/收起容器：消除手风琴硬切跳变，收起时自动 inert 避免焦点误入 */
export function Collapse({
  open,
  children,
  className,
  innerClassName,
  unmountOnExit = false,
}: {
  open: boolean;
  children: ReactNode;
  className?: string;
  innerClassName?: string;
  unmountOnExit?: boolean;
}) {
  const [rendered, setRendered] = useState(open);
  const [shown, setShown] = useState(open);
  const innerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) {
      setRendered(true);
      if (prefersReducedMotion()) {
        setShown(true);
        return;
      }
      const raf = window.requestAnimationFrame(() => setShown(true));
      return () => window.cancelAnimationFrame(raf);
    }
    setShown(false);
    if (!unmountOnExit) return;
    if (prefersReducedMotion()) {
      setRendered(false);
      return;
    }
    const t = window.setTimeout(() => setRendered(false), 230);
    return () => window.clearTimeout(t);
  }, [open, unmountOnExit]);

  useEffect(() => {
    const el = innerRef.current as (HTMLDivElement & { inert?: boolean }) | null;
    if (el) el.inert = !open;
  }, [open, rendered]);

  if (unmountOnExit && !rendered) return null;

  return (
    <div className={cn("collapse-grid", className)} data-open={shown ? "true" : "false"} aria-hidden={!open || undefined}>
      <div ref={innerRef} className={cn("collapse-inner", innerClassName)}>
        {children}
      </div>
    </div>
  );
}

/** 胶囊式开关（保留给旧代码使用） */
export function Chip({
  active, onClick, children, title, disabled,
}: { active: boolean; onClick: () => void; children: ReactNode; title?: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs transition-[color,background-color,border-color,transform] duration-150 ease-out active:scale-[0.97]",
        "disabled:pointer-events-none disabled:opacity-40",
        active ? "border-accent/50 bg-accent/10 text-accent" : "border-hairline-strong text-muted hover:bg-hover hover:text-fg",
      )}
    >
      {children}
    </button>
  );
}

/** Magpie 风格的拨动开关 */
export function Switch({ checked, onChange, disabled, label }: { checked: boolean; onChange?: (v: boolean) => void; disabled?: boolean; label?: string }) {
  // 没有 onChange 时只做显示（放在可点击的菜单行里，避免按钮嵌套按钮）
  const Tag = onChange ? "button" : "span";
  return (
    <Tag
      type={onChange ? "button" : undefined}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={onChange ? disabled : undefined}
      onClick={onChange ? () => onChange(!checked) : undefined}
      className={cn(
        "relative inline-flex h-[18px] w-[30px] shrink-0 items-center rounded-full transition-colors duration-200 disabled:opacity-40",
        checked ? "bg-fg" : "bg-line",
      )}
    >
      <span
        className={cn(
          "absolute h-[14px] w-[14px] rounded-full shadow-sm transition-transform duration-200 ease-spring",
          checked ? "translate-x-[14px] bg-bg" : "translate-x-[2px] bg-panel",
        )}
      />
    </Tag>
  );
}

/** 分段选择：带弹簧阻尼滑动高亮滑块 */
export function Segmented<T extends string | number>({
  value, options, onChange, size = "md", className,
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (v: T) => void;
  size?: "sm" | "md";
  className?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const btnRefs = useRef<Map<string, HTMLButtonElement>>(new Map());
  const [indicator, setIndicator] = useState<{ left: number; width: number; ready: boolean }>({ left: 0, width: 0, ready: false });
  const animatedRef = useRef(false);

  const measure = () => {
    const el = btnRefs.current.get(String(value));
    if (!el) return;
    setIndicator({ left: el.offsetLeft, width: el.offsetWidth, ready: true });
  };

  useLayoutEffect(() => {
    measure();
    if (!animatedRef.current) {
      const raf = window.requestAnimationFrame(() => {
        animatedRef.current = true;
      });
      return () => window.cancelAnimationFrame(raf);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, options.length]);

  useEffect(() => {
    const c = containerRef.current;
    if (!c || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(c);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  return (
    <div ref={containerRef} className={cn("relative inline-flex items-center rounded-lg bg-hover/85 p-0.5", className)}>
      {indicator.ready && indicator.width > 0 && (
        <span
          aria-hidden
          className={cn(
            "pointer-events-none absolute bottom-0.5 top-0.5 left-0 rounded-md bg-panel shadow-pill dark:ring-1 dark:ring-white/[0.08]",
            animatedRef.current && "transition-[transform,width] duration-200 ease-spring",
          )}
          style={{ width: indicator.width, transform: `translate3d(${indicator.left}px, 0, 0)` }}
        />
      )}
      {options.map((o) => {
        const active = value === o.value;
        return (
          <button
            key={String(o.value)}
            ref={(el) => {
              const k = String(o.value);
              if (el) btnRefs.current.set(k, el);
              else btnRefs.current.delete(k);
            }}
            type="button"
            title={o.title}
            onClick={() => onChange(o.value)}
            className={cn(
              "relative z-[1] rounded-md px-2.5 font-medium transition-colors duration-150 ease-out active:scale-[0.98]",
              size === "sm" ? "h-6 text-[12px]" : "h-7 text-[12.5px]",
              active ? "text-fg" : "text-muted hover:text-fg",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

type PopoverParentCtx = {
  registerDescendant: (el: HTMLElement) => () => void;
};
const PopoverCtx = createContext<PopoverParentCtx | null>(null);

/** 点击触发的浮层：Portal 顶层渲染（永不被父级 overflow-hidden 裁切）+ 视口自动翻转 + 双向进退场动效 */
export function Popover({
  trigger, children, align = "left", side = "bottom", className, wrapperClassName, open: controlled, onOpenChange,
}: {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  side?: "bottom" | "top";
  className?: string;
  wrapperClassName?: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const parentCtx = useContext(PopoverCtx);
  const [inner, setInner] = useState(false);
  const open = controlled ?? inner;
  const setOpen = (v: boolean) => {
    if (controlled === undefined) setInner(v);
    onOpenChange?.(v);
  };
  const [mounted, setMounted] = useState(open);
  const [closing, setClosing] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; side: "bottom" | "top"; ready: boolean }>({
    top: 0, left: 0, side, ready: false,
  });
  const ref = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const descendantsRef = useRef<Set<HTMLElement>>(new Set());

  const myCtx = useRef<PopoverParentCtx>({
    registerDescendant: (el: HTMLElement) => {
      descendantsRef.current.add(el);
      const offParent = parentCtx?.registerDescendant(el);
      return () => {
        descendantsRef.current.delete(el);
        offParent?.();
      };
    },
  });
  myCtx.current.registerDescendant = (el: HTMLElement) => {
    descendantsRef.current.add(el);
    const offParent = parentCtx?.registerDescendant(el);
    return () => {
      descendantsRef.current.delete(el);
      offParent?.();
    };
  };

  useEffect(() => {
    if (open) {
      setPos((p) => ({ ...p, side, ready: false }));
      setMounted(true);
      setClosing(false);
      return;
    }
    if (!mounted) return;
    if (prefersReducedMotion()) {
      setMounted(false);
      setClosing(false);
      return;
    }
    setClosing(true);
    const t = window.setTimeout(() => {
      setMounted(false);
      setClosing(false);
    }, 135);
    return () => window.clearTimeout(t);
  }, [open, mounted, side]);

  // 注册给祖先 Popover，确保多层嵌套菜单（如 阵容 -> 角色模型选择器）点击子菜单时不误关父菜单
  useEffect(() => {
    if (!mounted || !panelRef.current || !parentCtx) return;
    return parentCtx.registerDescendant(panelRef.current);
  }, [mounted, parentCtx]);

  // 基于触发器 rect 计算 fixed 坐标 + 上下自动翻转 + 左右视口安全边距钳位
  useLayoutEffect(() => {
    if (!open || !mounted) return;
    const update = () => {
      const anchor = ref.current;
      const panel = panelRef.current;
      if (!anchor || !panel) return;
      const gap = 6;
      const margin = 10;
      const a = anchor.getBoundingClientRect();
      const pw = panel.offsetWidth;
      const ph = panel.offsetHeight;
      const vw = window.innerWidth;
      const vh = window.innerHeight;

      let resolvedSide: "bottom" | "top" = side;
      if (side === "bottom" && a.bottom + gap + ph + margin > vh && a.top - gap - ph >= margin) {
        resolvedSide = "top";
      } else if (side === "top" && a.top - gap - ph < margin && a.bottom + gap + ph + margin <= vh) {
        resolvedSide = "bottom";
      }

      let top = resolvedSide === "bottom" ? a.bottom + gap : a.top - gap - ph;
      top = Math.max(margin, Math.min(top, vh - ph - margin));

      let left = align === "left" ? a.left : a.right - pw;
      left = Math.max(margin, Math.min(left, vw - pw - margin));

      setPos({ top: Math.round(top), left: Math.round(left), side: resolvedSide, ready: true });
    };
    update();
    const ro = typeof ResizeObserver !== "undefined" && panelRef.current ? new ResizeObserver(update) : null;
    if (ro && panelRef.current) ro.observe(panelRef.current);
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [open, mounted, side, align]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (ref.current?.contains(target)) return;
      if (panelRef.current?.contains(target)) return;
      for (const el of descendantsRef.current) {
        if (el.contains(target)) return;
      }
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  return (
    <div ref={ref} className={cn("relative shrink-0", wrapperClassName)}>
      {trigger({ open, toggle: () => setOpen(!open) })}
      {mounted &&
        createPortal(
          <PopoverCtx.Provider value={myCtx.current}>
            <div
              className={cn("fixed z-[75]", closing && "pointer-events-none")}
              style={{
                top: pos.top,
                left: pos.left,
                visibility: pos.ready ? "visible" : "hidden",
              }}
            >
              <div
                ref={panelRef}
                className={cn(
                  "max-w-[calc(100vw-16px)] rounded-xl border border-hairline-strong bg-panel shadow-pop",
                  closing
                    ? pos.side === "bottom" ? "animate-popOut" : "animate-popUpOut"
                    : pos.side === "bottom" ? "animate-popIn" : "animate-popUp",
                  pos.side === "bottom" && align === "left" && "origin-top-left",
                  pos.side === "bottom" && align === "right" && "origin-top-right",
                  pos.side === "top" && align === "left" && "origin-bottom-left",
                  pos.side === "top" && align === "right" && "origin-bottom-right",
                  className,
                )}
              >
                {children(() => setOpen(false))}
              </div>
            </div>
          </PopoverCtx.Provider>,
          document.body,
        )}
    </div>
  );
}

export function MenuLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("px-2.5 pb-1 pt-2 text-[11.5px] font-medium text-subtle", className)}>{children}</div>;
}

export function MenuSeparator() {
  return <div className="my-1 h-px bg-[var(--hairline)]" />;
}

/** 浮层菜单里的一行 */
export function MenuItem({
  icon: Icon, iconClass, label, desc, checked, right, onClick, danger, disabled, className,
}: {
  icon?: LucideIcon;
  iconClass?: string;
  label: ReactNode;
  desc?: ReactNode;
  checked?: boolean;
  right?: ReactNode;
  onClick?: () => void;
  danger?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "flex w-full items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-left transition-colors duration-100 hover:bg-hover/85 disabled:opacity-40",
        danger && "text-red-600 dark:text-red-400",
        className,
      )}
    >
      {Icon && <Icon size={15} strokeWidth={1.75} className={cn("mt-[2px] shrink-0", iconClass ?? "text-muted")} />}
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] leading-5">{label}</span>
        {desc && <span className="mt-0.5 block text-[12px] leading-[18px] text-subtle">{desc}</span>}
      </span>
      {right}
      {checked !== undefined && <Check size={15} className={cn("mt-[2px] shrink-0", checked ? "text-fg" : "invisible")} />}
    </button>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex gap-[3px]", className)} aria-label="进行中">
      {[0, 1, 2].map((i) => (
        <span key={i} className="h-1 w-1 rounded-full bg-current animate-pulseDot" style={{ animationDelay: `${i * 0.15}s` }} />
      ))}
    </span>
  );
}

/** 细圆环加载指示 */
export function Ring({ size = 13, className }: { size?: number; className?: string }) {
  return (
    <span
      className={cn("inline-block shrink-0 animate-spin rounded-full border-[1.5px] border-current border-r-transparent", className)}
      style={{ width: size, height: size }}
      aria-label="进行中"
    />
  );
}

/** 秒表：active 时每秒刷新 */
export function useNow(active: boolean, interval = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(t);
  }, [active, interval]);
  return now;
}

/**
 * 通用分栏拖拽分割条：
 * - 在 flex 布局中占 0px 空间，向外延展 10px 居中抓取热区，永不被相邻 overflow-hidden 面板裁切；
 * - 拖拽时自动盖全屏透明层防止 iframe/编辑器吞事件；支持双击复位与键盘方向键微调。
 */
export function ResizeHandle({
  orientation = "vertical",
  label = "拖动调整大小",
  onStart,
  onDrag,
  onEnd,
  onReset,
  onStep,
  className,
}: {
  orientation?: "vertical" | "horizontal";
  label?: string;
  onStart?: () => void;
  onDrag: (delta: number) => void;
  onEnd?: () => void;
  onReset?: () => void;
  onStep?: (delta: number) => void;
  className?: string;
}) {
  const [dragging, setDragging] = useState(false);
  const startCoordRef = useRef(0);
  const latestDeltaRef = useRef(0);
  const rafRef = useRef<number | null>(null);
  const cbRef = useRef({ onStart, onDrag, onEnd });
  cbRef.current = { onStart, onDrag, onEnd };

  const isVert = orientation === "vertical";

  useEffect(() => {
    if (!dragging) return;
    const onMove = (e: PointerEvent) => {
      latestDeltaRef.current = (isVert ? e.clientX : e.clientY) - startCoordRef.current;
      if (rafRef.current === null) {
        rafRef.current = window.requestAnimationFrame(() => {
          rafRef.current = null;
          cbRef.current.onDrag(latestDeltaRef.current);
        });
      }
    };
    const finish = () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
        cbRef.current.onDrag(latestDeltaRef.current);
      }
      setDragging(false);
      cbRef.current.onEnd?.();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
    document.body.style.cursor = isVert ? "col-resize" : "row-resize";
    document.body.style.userSelect = "none";
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [dragging, isVert]);

  return (
    <>
      <div
        role="separator"
        tabIndex={0}
        aria-orientation={isVert ? "vertical" : "horizontal"}
        aria-label={label}
        title={`${label}（双击恢复默认）`}
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          e.preventDefault();
          startCoordRef.current = isVert ? e.clientX : e.clientY;
          latestDeltaRef.current = 0;
          cbRef.current.onStart?.();
          setDragging(true);
        }}
        onDoubleClick={() => onReset?.()}
        onKeyDown={(e) => {
          if (!onStep) return;
          const step = e.shiftKey ? 40 : 16;
          if (isVert && e.key === "ArrowLeft") {
            e.preventDefault();
            onStep(-step);
          } else if (isVert && e.key === "ArrowRight") {
            e.preventDefault();
            onStep(step);
          } else if (!isVert && e.key === "ArrowUp") {
            e.preventDefault();
            onStep(-step);
          } else if (!isVert && e.key === "ArrowDown") {
            e.preventDefault();
            onStep(step);
          }
        }}
        className={cn(
          "group/resize app-no-drag relative z-30 shrink-0 select-none outline-none",
          isVert ? "h-full w-0" : "h-0 w-full",
          className,
        )}
      >
        <div
          className={cn(
            "absolute flex items-center justify-center",
            isVert
              ? "inset-y-0 -left-[5px] w-[10px] cursor-col-resize"
              : "inset-x-0 -top-[5px] h-[10px] cursor-row-resize",
          )}
        >
          <span
            className={cn(
              "rounded-full transition-[background-color,opacity] duration-150",
              isVert ? "h-full w-[2px]" : "h-[2px] w-full",
              dragging
                ? "bg-mode opacity-90"
                : "bg-mode/50 opacity-0 group-hover/resize:opacity-100 group-hover/resize:delay-75 group-focus-visible/resize:opacity-100",
            )}
          />
        </div>
      </div>
      {dragging && (
        <div
          className={cn("fixed inset-0 z-[65]", isVert ? "cursor-col-resize" : "cursor-row-resize")}
        />
      )}
    </>
  );
}
