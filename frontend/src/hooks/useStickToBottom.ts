import { useCallback, useEffect, useRef, useState } from "react";

/**
 * 内容增长时，如果用户本来就在底部附近，就按帧合批跟随滚动到底部；
 * 向上滚动时立刻解除粘底，不与用户抢滚动条。
 */
export function useStickToBottom<T extends HTMLElement, C extends HTMLElement>() {
  const scrollRef = useRef<T>(null);
  const contentRef = useRef<C>(null);
  const stick = useRef(true);
  const atBottomRef = useRef(true);
  const rafRef = useRef<number | null>(null);
  const [atBottom, setAtBottom] = useState(true);

  const updateAtBottom = useCallback((next: boolean) => {
    if (atBottomRef.current === next) return;
    atBottomRef.current = next;
    setAtBottom(next);
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const onScroll = () => {
      const gap = el.scrollHeight - el.scrollTop - el.clientHeight;
      stick.current = gap < 140;
      updateAtBottom(gap < 44);
    };
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY < 0) stick.current = false;
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("wheel", onWheel, { passive: true });
    return () => {
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("wheel", onWheel);
    };
  }, [updateAtBottom]);

  useEffect(() => {
    const el = scrollRef.current;
    const content = contentRef.current;
    if (!el || !content) return;
    const ro = new ResizeObserver(() => {
      if (rafRef.current !== null) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = null;
        if (stick.current) {
          el.scrollTop = el.scrollHeight;
          updateAtBottom(true);
        } else {
          updateAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 44);
        }
      });
    });
    ro.observe(content);
    return () => {
      ro.disconnect();
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [updateAtBottom]);

  const scrollToBottom = useCallback((smooth = false) => {
    const el = scrollRef.current;
    if (!el) return;
    stick.current = true;
    updateAtBottom(true);
    if (smooth) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    else el.scrollTop = el.scrollHeight;
  }, [updateAtBottom]);

  return { scrollRef, contentRef, scrollToBottom, atBottom };
}
