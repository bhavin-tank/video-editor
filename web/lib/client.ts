"use client";
import { useCallback, useEffect, useRef, useState } from "react";

export async function getJSON<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
  const data = await res.json().catch(() => ({ error: `The server answered ${res.status}.` }));
  if (!res.ok || (data && data.error)) throw new Error(data?.error || `The server answered ${res.status}.`);
  return data as T;
}

export async function send<T = unknown>(url: string, body?: unknown, method = "POST"): Promise<T> {
  const res = await fetch(url, { method, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({ error: `The server answered ${res.status}.` }));
  if (!res.ok || (data && data.error)) throw new Error(data?.error || `The server answered ${res.status}.`);
  return data as T;
}

/** Loads a URL, optionally again every `every` ms. Keeps the last good data while reloading. */
export function useApi<T>(url: string | null, every = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!!url);
  const current = useRef(url);
  const reload = useCallback(async () => {
    if (!url) return;
    try {
      const got = await getJSON<T>(url);
      if (current.current === url) {
        setData(got);
        setError("");
      }
    } catch (e) {
      if (current.current === url) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (current.current === url) setLoading(false);
    }
  }, [url]);
  useEffect(() => {
    current.current = url;
    setLoading(!!url);
    reload();
    if (!url || !every) return;
    const timer = setInterval(reload, every);
    return () => clearInterval(timer);
  }, [url, every, reload]);
  return { data, error, loading, reload };
}

export const vx = (call: string, args: Record<string, string> = {}) => `/api/vx?${new URLSearchParams({ call, ...args })}`;
export const media = (path: string, job?: string, download = false) =>
  `/api/media?${new URLSearchParams({ path, ...(job ? { job } : {}), ...(download ? { download: "1" } : {}) })}`;

export function clock(seconds: number): string {
  const s = Math.max(0, seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = s % 60;
  const tail = rest < 10 && (h || m) ? `0${rest.toFixed(s < 60 ? 1 : 0)}` : rest.toFixed(s < 60 ? 1 : 0);
  return h ? `${h}:${String(m).padStart(2, "0")}:${tail.padStart(2, "0")}` : m ? `${m}:${tail}` : `${tail}s`;
}

export function ago(ms: number): string {
  const s = (Date.now() - ms) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ms).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export const megabytes = (bytes: number) => (bytes > 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);
