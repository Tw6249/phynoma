import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { FileDiff, Files, FlaskConical, Globe, Loader2, MessagesSquare, PanelLeftClose, PanelLeftOpen, SquareTerminal, X } from "lucide-react";
import { storageGet, storageSet } from "../lib/config";
import { MOD_KEY } from "../lib/desktop";
import { useExtensions } from "../lib/extensions";
import { cn, Kbd, ResizeHandle } from "../components/ui";
import { WindowControls } from "../components/WindowControls";
import { useWorkbench, type PanelTab } from "./WorkbenchContext";
import { FileTree } from "./FileTree";
import { FileTabs, FileView } from "./FileView";

const ChangesPanel = lazy(() => import("./ChangesPanel").then((m) => ({ default: m.ChangesPanel })));
const HypothesesPanel = lazy(() => import("./HypothesesPanel").then((m) => ({ default: m.HypothesesPanel })));
const BrowserPanel = lazy(() => import("./BrowserPanel").then((m) => ({ default: m.BrowserPanel })));
const TerminalPanel = lazy(() => import("./TerminalPanel").then((m) => ({ default: m.TerminalPanel })));
const SideChatPanel = lazy(() => import("./SideChatPanel").then((m) => ({ default: m.SideChatPanel })));

const ALL_TABS: { id: PanelTab; label: string; icon: typeof Files; extPanel?: string }[] = [
  { id: "files", label: "文件", icon: Files },
  { id: "changes", label: "改动", icon: FileDiff },
  { id: "sidechat", label: "侧聊", icon: MessagesSquare, extPanel: "sidechat" },
  { id: "hypotheses", label: "账本", icon: FlaskConical, extPanel: "hypotheses" },
  { id: "browser", label: "浏览器", icon: Globe },
  { id: "terminal", label: "终端", icon: SquareTerminal },
];

const TREE_KEY = "studio.panel.tree";
const TREE_WIDTH_KEY = "studio.panel.tree.width";
const TREE_DEFAULT_WIDTH = 210;

export function RightPanel() {
  const wb = useWorkbench();
  const ext = useExtensions();
  const visibleTabs = ALL_TABS.filter((t) => !t.extPanel || ext.hasPanel(t.extPanel));

  useEffect(() => {
    if (!visibleTabs.some((t) => t.id === wb.tab)) {
      wb.setTab("files");
    }
  }, [visibleTabs, wb]);
  const [draggingPanel, setDraggingPanel] = useState(false);
  const [treeOpen, setTreeOpen] = useState(() => storageGet(TREE_KEY) !== "closed");
  const [treeWidth, setTreeWidthState] = useState(() => {
    const w = Number(storageGet(TREE_WIDTH_KEY));
    return Number.isFinite(w) && w >= 140 && w <= 420 ? w : TREE_DEFAULT_WIDTH;
  });
  const [draggingTree, setDraggingTree] = useState(false);
  const [visitedTabs, setVisitedTabs] = useState<Set<PanelTab>>(() => new Set([wb.tab]));
  const [canvasWidth, setCanvasWidth] = useState(() => (typeof window !== "undefined" ? window.innerWidth : 1280));

  const asideRef = useRef<HTMLElement>(null);
  const panelDragStartRef = useRef(wb.width);
  const panelLiveWidthRef = useRef(wb.width);
  panelLiveWidthRef.current = wb.width;

  const treeWrapRef = useRef<HTMLDivElement>(null);
  const treeDragStartRef = useRef(treeWidth);
  const treeLiveWidthRef = useRef(treeWidth);
  treeLiveWidthRef.current = treeWidth;

  const clampPanelWidth = useCallback((w: number, avail?: number) => {
    const containerW = avail ?? asideRef.current?.parentElement?.clientWidth ?? window.innerWidth;
    const maxByRatio = containerW * 0.72;
    const maxKeepingMain = containerW > 640 ? containerW - 320 : containerW - 240;
    const max = Math.max(260, Math.min(maxByRatio, Math.max(260, maxKeepingMain)));
    const min = Math.min(320, max);
    return Math.round(Math.min(max, Math.max(min, w)));
  }, []);

  const effectiveWidth = clampPanelWidth(wb.width, canvasWidth);

  const clampTreeWidth = useCallback((w: number, panelWOverride?: number) => {
    const panelW = panelWOverride ?? asideRef.current?.offsetWidth ?? effectiveWidth;
    const max = Math.max(140, Math.min(420, panelW - 180));
    const min = Math.min(140, max);
    return Math.round(Math.min(max, Math.max(min, w)));
  }, [effectiveWidth]);

  const effectiveTreeWidth = clampTreeWidth(treeWidth, effectiveWidth);

  const setTreeWidth = useCallback((w: number) => {
    const clamped = clampTreeWidth(w);
    setTreeWidthState(clamped);
    storageSet(TREE_WIDTH_KEY, String(clamped));
  }, [clampTreeWidth]);

  useEffect(() => {
    const parent = asideRef.current?.parentElement;
    const update = () => {
      const next = parent?.clientWidth || window.innerWidth;
      if (next > 0) setCanvasWidth(next);
    };
    update();
    const ro = parent && typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    if (ro && parent) ro.observe(parent);
    window.addEventListener("resize", update);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", update);
    };
  }, []);

  // 滑动 Tab 指示器测量
  const tabScrollerRef = useRef<HTMLDivElement>(null);
  const tabListRef = useRef<HTMLDivElement>(null);
  const tabBtnRefs = useRef<Map<PanelTab, HTMLButtonElement>>(new Map());
  const [tabIndicator, setTabIndicator] = useState<{ left: number; width: number; ready: boolean }>({ left: 0, width: 0, ready: false });
  const tabAnimatedRef = useRef(false);

  const measureTab = () => {
    const el = tabBtnRefs.current.get(wb.tab);
    if (!el) return;
    setTabIndicator({ left: el.offsetLeft, width: el.offsetWidth, ready: true });
  };

  useLayoutEffect(() => {
    if (!wb.panelOpen) return;
    measureTab();
    const activeEl = tabBtnRefs.current.get(wb.tab);
    activeEl?.scrollIntoView({ block: "nearest", inline: "nearest", container: "nearest" } as ScrollIntoViewOptions);
    if (!tabAnimatedRef.current) {
      const raf = window.requestAnimationFrame(() => {
        tabAnimatedRef.current = true;
      });
      return () => window.cancelAnimationFrame(raf);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.tab, wb.panelOpen]);

  useEffect(() => {
    const c = tabListRef.current;
    if (!c || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measureTab);
    ro.observe(c);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.tab]);

  useEffect(() => {
    setVisitedTabs((prev) => (prev.has(wb.tab) ? prev : new Set(prev).add(wb.tab)));
  }, [wb.tab]);

  useEffect(() => {
    const el = asideRef.current as (HTMLElement & { inert?: boolean }) | null;
    if (el) el.inert = !wb.panelOpen;
  }, [wb.panelOpen]);

  const toggleTree = () => {
    setTreeOpen((o) => {
      storageSet(TREE_KEY, o ? "closed" : "open");
      return !o;
    });
  };

  return (
    <>
      {wb.panelOpen && (
        <ResizeHandle
          orientation="vertical"
          label="拖动调整右侧工作台宽度"
          onStart={() => {
            panelDragStartRef.current = asideRef.current?.offsetWidth ?? wb.width;
            panelLiveWidthRef.current = panelDragStartRef.current;
            setDraggingPanel(true);
          }}
          onDrag={(delta) => {
            const next = clampPanelWidth(panelDragStartRef.current - delta);
            panelLiveWidthRef.current = next;
            if (asideRef.current) asideRef.current.style.width = `${next}px`;
          }}
          onEnd={() => {
            wb.setWidth(panelLiveWidthRef.current);
            setDraggingPanel(false);
          }}
          onReset={() => wb.setWidth(560)}
          onStep={(d) => wb.setWidth(clampPanelWidth(wb.width - d))}
        />
      )}

      <aside
        ref={asideRef}
        aria-hidden={!wb.panelOpen || undefined}
        className={cn(
          "relative flex h-full shrink-0 flex-col overflow-hidden bg-bg",
          wb.panelOpen ? "border-l border-hairline opacity-100" : "border-l-0 opacity-0",
          !draggingPanel && "transition-[width,opacity] duration-200 ease-spring",
        )}
        style={{ width: wb.panelOpen ? effectiveWidth : 0 }}
      >
        <div className="app-drag window-chrome flex h-11 shrink-0 items-center gap-1 border-b border-hairline pl-2">
          <div
            ref={tabScrollerRef}
            role="tablist"
            aria-label="工作台面板"
            onWheel={(e) => {
              const el = tabScrollerRef.current;
              if (!el || el.scrollWidth <= el.clientWidth) return;
              if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
                el.scrollLeft += e.deltaY;
              }
            }}
            className="tab-scroller app-no-drag min-w-0 flex-1 py-1"
          >
            <div ref={tabListRef} className="relative inline-flex min-w-max items-center gap-0.5 rounded-lg bg-soft/75 p-0.5">
              {tabIndicator.ready && tabIndicator.width > 0 && (
                <span
                  aria-hidden
                  className={cn(
                    "pointer-events-none absolute bottom-0.5 top-0.5 left-0 rounded-md bg-panel shadow-pill dark:ring-1 dark:ring-white/[0.08]",
                    tabAnimatedRef.current && "transition-[transform,width] duration-200 ease-spring",
                  )}
                  style={{ width: tabIndicator.width, transform: `translate3d(${tabIndicator.left}px, 0, 0)` }}
                />
              )}
              {visibleTabs.map((t) => {
                const Icon = t.icon;
                const active = wb.tab === t.id;
                return (
                  <button
                    key={t.id}
                    ref={(el) => {
                      if (el) tabBtnRefs.current.set(t.id, el);
                      else tabBtnRefs.current.delete(t.id);
                    }}
                    role="tab"
                    aria-selected={active}
                    type="button"
                    onClick={() => wb.setTab(t.id)}
                    className={cn(
                      "relative z-[1] flex h-7 shrink-0 snap-start items-center gap-1.5 whitespace-nowrap rounded-md px-2 text-[12.5px] transition-colors duration-150 active:scale-[0.97]",
                      active ? "font-medium text-fg" : "text-muted hover:text-fg",
                    )}
                  >
                    <Icon size={13.5} className={cn("shrink-0", active && "text-mode")} />
                    {t.label}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="app-no-drag flex h-full shrink-0 items-center pr-1.5">
            <button
              type="button"
              title="关闭右侧面板"
              aria-label="关闭右侧面板"
              onClick={() => wb.setPanelOpen(false)}
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-hover hover:text-fg active:scale-[0.94]"
            >
              <X size={14.5} />
            </button>
          </div>
          {wb.panelOpen && <WindowControls />}
        </div>

        {/* 标签首次访问时懒加载并保持挂载（浏览器、终端的状态不丢），隐藏标签跳过后台轮询 */}
        <div className="right-panel-body relative min-h-0 flex-1">
          <div className={cn("absolute inset-0 flex", wb.tab !== "files" && "hidden")}>
            {wb.workspace ? (
              <>
                <div
                  ref={treeWrapRef}
                  className={cn(
                    "flex shrink-0 flex-col overflow-hidden bg-sidebar/50",
                    !draggingTree && "transition-[width,opacity] duration-200 ease-spring",
                    treeOpen ? "border-r border-hairline opacity-100" : "border-r-0 opacity-0",
                  )}
                  style={{ width: treeOpen ? effectiveTreeWidth : 0 }}
                >
                  <div className="h-full w-full min-w-[140px]">
                    <FileTree />
                  </div>
                </div>
                {treeOpen && (
                  <ResizeHandle
                    orientation="vertical"
                    label="拖动调整文件树宽度"
                    onStart={() => {
                      treeDragStartRef.current = treeWrapRef.current?.offsetWidth ?? treeWidth;
                      treeLiveWidthRef.current = treeDragStartRef.current;
                      setDraggingTree(true);
                    }}
                    onDrag={(delta) => {
                      const next = clampTreeWidth(treeDragStartRef.current + delta);
                      treeLiveWidthRef.current = next;
                      if (treeWrapRef.current) treeWrapRef.current.style.width = `${next}px`;
                    }}
                    onEnd={() => {
                      setTreeWidth(treeLiveWidthRef.current);
                      setDraggingTree(false);
                    }}
                    onReset={() => setTreeWidth(TREE_DEFAULT_WIDTH)}
                    onStep={(d) => setTreeWidth(treeWidth + d)}
                  />
                )}
                <div className="flex min-w-0 flex-1 flex-col">
                  <div className="flex items-stretch">
                    <button
                      type="button"
                      title={treeOpen ? "收起文件树" : "展开文件树"}
                      onClick={toggleTree}
                      className="flex h-8 w-8 shrink-0 items-center justify-center border-b border-r border-hairline text-subtle transition-colors hover:bg-hover hover:text-fg"
                    >
                      {treeOpen ? <PanelLeftClose size={14} /> : <PanelLeftOpen size={14} />}
                    </button>
                    <div className="min-w-0 flex-1">
                      <FileTabs />
                      {wb.files.length === 0 && <div className="h-8 border-b border-hairline" />}
                    </div>
                  </div>
                  <div className="min-h-0 flex-1">
                    <FileView />
                  </div>
                </div>
              </>
            ) : (
              <NoWorkspace />
            )}
          </div>
          <div className={cn("absolute inset-0", wb.tab !== "changes" && "hidden")}>
            {visitedTabs.has("changes") && (
              <Suspense fallback={<TabLoading />}>
                <ChangesPanel active={wb.panelOpen && wb.tab === "changes"} />
              </Suspense>
            )}
          </div>
          <div className={cn("absolute inset-0", wb.tab !== "hypotheses" && "hidden")}>
            {visitedTabs.has("hypotheses") && (
              <Suspense fallback={<TabLoading />}>
                <HypothesesPanel active={wb.panelOpen && wb.tab === "hypotheses"} />
              </Suspense>
            )}
          </div>
          <div className={cn("absolute inset-0", wb.tab !== "browser" && "hidden")}>
            {visitedTabs.has("browser") && (
              <Suspense fallback={<TabLoading />}>
                <BrowserPanel />
              </Suspense>
            )}
          </div>
          <div className={cn("absolute inset-0", wb.tab !== "terminal" && "hidden")}>
            {visitedTabs.has("terminal") && (
              <Suspense fallback={<TabLoading />}>
                <TerminalPanel visible={wb.panelOpen && wb.tab === "terminal"} />
              </Suspense>
            )}
          </div>
          <div className={cn("absolute inset-0", wb.tab !== "sidechat" && "hidden")}>
            {visitedTabs.has("sidechat") && (
              <Suspense fallback={<TabLoading />}>
                <SideChatPanel active={wb.panelOpen && wb.tab === "sidechat"} />
              </Suspense>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}

function TabLoading() {
  return (
    <div className="flex h-full items-center justify-center text-subtle">
      <Loader2 size={18} className="animate-spin" />
    </div>
  );
}

function NoWorkspace() {
  return (
    <div className="flex h-full flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-2xl border border-hairline bg-panel shadow-pill">
        <Files size={20} className="text-subtle" />
      </span>
      <div className="space-y-1">
        <div className="text-[13px] font-medium text-fg/85">当前会话未绑定工作区</div>
        <div className="text-[12px] text-subtle">在顶栏选择项目文件夹，或按 <Kbd>{MOD_KEY}</Kbd> <Kbd>K</Kbd> 快速打开。</div>
      </div>
    </div>
  );
}
