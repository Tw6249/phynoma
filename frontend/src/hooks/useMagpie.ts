import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Health, ModelInfo, Preset, Quota } from "../lib/types";

function usePoll<T>(fn: () => Promise<T>, intervalMs: number, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setData(await fn());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [fn]);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const t = window.setInterval(refresh, intervalMs);
    return () => window.clearInterval(t);
  }, [refresh, intervalMs, enabled]);

  return { data, error, refresh };
}

export function useHealth() {
  const { data, error, refresh } = usePoll<Health>(api.health, 15_000);
  return { health: data, backendDown: !!error && !data, error, refresh };
}

const fetchQuotas = () => api.quotas().then((r) => r.data ?? []);

export function useQuotas(enabled: boolean) {
  const { data, refresh } = usePoll<Quota[]>(fetchQuotas, 60_000, enabled);
  return { quotas: data ?? [], refresh };
}

export function useModels(enabled: boolean) {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (refresh = false) => {
    try {
      const r = await api.models(refresh);
      setModels(r.models);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    if (enabled) void load();
  }, [enabled, load]);
  return { models, error, reload: load };
}

export function usePresets() {
  const [presets, setPresets] = useState<Preset[]>([]);
  const load = useCallback(async () => {
    try {
      setPresets((await api.presets()).presets);
    } catch {
      /* 后端离线时保持旧值 */
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  return { presets, reload: load };
}
