import { useCallback, useEffect, useReducer, useRef } from "react";
import { api, EVENT_TYPES, subscribeEventStream } from "../lib/api";
import { initialRunState, runReducer, type RunState } from "../lib/runReducer";
import type { RunEvent, RunStatus } from "../lib/types";

const TERMINAL_STATUSES: ReadonlySet<RunStatus> = new Set(["completed", "failed", "cancelled"]);
const IMMEDIATE_EVENTS: ReadonlySet<string> = new Set([
  "done", "await_approval", "approval_request", "approval_resolved",
  "question_request", "question_resolved", "error", "budget_exceeded",
  "step_start", "step_end", "tool_call", "tool_result", "hypothesis_saved", "research_verdict",
]);

function hydrateInitial(args: { status: RunStatus; initialEvents?: RunEvent[] }): RunState {
  const base = initialRunState(args.status);
  if (!args.initialEvents?.length) return base;
  return runReducer(base, { kind: "events", events: args.initialEvents });
}

/**
 * 一个运行的事件状态：
 * - 优先从会话一次性预加载的 initialEvents 同步水合（已结束轮次零额外请求）；
 * - 运行中用 EventSource 续订，高频 token/reasoning 事件按 requestAnimationFrame 每帧合批 dispatch，
 *   消除逐事件重渲染导致的掉帧与抖动。
 */
export function useRunStream(
  runId: string,
  initialStatus: RunStatus,
  onLiveEvent?: (ev: RunEvent) => void,
  initialEvents?: RunEvent[],
) {
  const [state, dispatch] = useReducer(runReducer, { status: initialStatus, initialEvents }, hydrateInitial);
  const esRef = useRef<(() => void) | null>(null);
  const seqRef = useRef(
    initialEvents?.length ? Math.max(0, ...initialEvents.map((e) => e.seq)) : 0,
  );
  const hydratedRef = useRef(initialEvents !== undefined);
  const aliveRef = useRef(true);
  const liveRef = useRef(onLiveEvent);
  liveRef.current = onLiveEvent;
  const pendingRef = useRef<RunEvent[]>([]);
  const rafRef = useRef<number | null>(null);

  const flushPending = useCallback(() => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (pendingRef.current.length === 0) return;
    const batch = pendingRef.current;
    pendingRef.current = [];
    dispatch({ kind: "events", events: batch });
  }, []);

  const close = useCallback(() => {
    esRef.current?.();
    esRef.current = null;
    flushPending();
  }, [flushPending]);

  const catchUp = useCallback(async () => {
    try {
      const r = await api.run(runId, true);
      if (!aliveRef.current) return;
      const events = (r.events ?? []).filter((e) => e.seq > seqRef.current);
      if (events.length) {
        seqRef.current = Math.max(seqRef.current, ...events.map((e) => e.seq));
        dispatch({ kind: "events", events });
      }
      if (!r.active && r.run.status !== "running") dispatch({ kind: "status", status: r.run.status });
      return r;
    } catch {
      return undefined;
    }
  }, [runId]);

  const subscribe = useCallback(() => {
    close();
    let stopStream: (() => void) | null = null;
    stopStream = subscribeEventStream(
      `/api/runs/${runId}/events?after=${seqRef.current}`,
      EVENT_TYPES,
      (type, rawData) => {
        let payload: { seq: number; data: unknown; ts: number };
        try {
          payload = JSON.parse(rawData);
        } catch {
          return;
        }
        const ev: RunEvent = { seq: payload.seq, type, data: payload.data, ts: payload.ts };
        const fresh = ev.seq > seqRef.current;
        if (fresh) seqRef.current = ev.seq;
        pendingRef.current.push(ev);
        if (IMMEDIATE_EVENTS.has(type)) {
          flushPending();
        } else if (rafRef.current === null) {
          rafRef.current = window.requestAnimationFrame(() => {
            rafRef.current = null;
            const batch = pendingRef.current;
            if (!batch.length) return;
            pendingRef.current = [];
            dispatch({ kind: "events", events: batch });
          });
        }
        if (fresh) liveRef.current?.(ev); // 只对实时事件触发副作用（刷新文件树等），历史回放不触发
        if (type === "done" || type === "await_approval") {
          stopStream?.();
          if (esRef.current === stopStream) esRef.current = null;
        }
      },
      () => {
        // 服务端结束流或断线：确认运行是否仍在进行，否则停止重连并补齐事件
        void catchUp().then((r) => {
          if (!r) return; // 后端不可达：交给浏览器继续重连
          if (!r.active && r.run.status !== "running") {
            stopStream?.();
            if (esRef.current === stopStream) esRef.current = null;
          }
        });
      },
    );
    esRef.current = stopStream;
  }, [runId, close, catchUp, flushPending]);

  useEffect(() => {
    if (!initialEvents?.length) return;
    const newer = initialEvents.filter((e) => e.seq > seqRef.current);
    if (!newer.length) return;
    seqRef.current = Math.max(seqRef.current, ...newer.map((e) => e.seq));
    dispatch({ kind: "events", events: newer });
  }, [initialEvents]);

  useEffect(() => {
    aliveRef.current = true;
    let cancelled = false;
    if (hydratedRef.current && TERMINAL_STATUSES.has(initialStatus)) {
      // 已随会话一次性预加载的终态轮次：零额外请求
      return () => {
        aliveRef.current = false;
        close();
      };
    }
    if (hydratedRef.current && initialStatus === "running") {
      subscribe();
    } else if (!hydratedRef.current) {
      void (async () => {
        const r = await catchUp();
        if (cancelled || !r) return;
        if (r.active || r.run.status === "running") subscribe();
      })();
    }
    return () => {
      cancelled = true;
      aliveRef.current = false;
      close();
    };
  }, [runId, initialStatus, catchUp, subscribe, close]);

  const markRunning = useCallback(() => dispatch({ kind: "status", status: "running" }), []);

  return { state, subscribe, markRunning };
}
