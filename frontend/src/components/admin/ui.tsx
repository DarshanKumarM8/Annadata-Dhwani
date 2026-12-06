// Owner: Darshan. Small helpers shared by the admin console sections.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../../lib/api";

export function errText(e: unknown): string {
  if (e instanceof ApiError) return e.body?.message ?? e.body?.error ?? `HTTP ${e.status}`;
  return e instanceof Error ? e.message : "Request failed.";
}

/** Loads `path` once and again whenever reload() is called. */
export function useLoad<T = any>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try {
      setData(await api.get(path));
      setError("");
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, loading, reload };
}

/** Runs a change, shows the server's message on failure, then reloads. */
export function useAct(after: () => void) {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const run = async (fn: () => Promise<any>, okText = "Saved.") => {
    try {
      const r = await fn();
      setMsg({ ok: true, text: okText });
      after();
      return r;
    } catch (e) {
      setMsg({ ok: false, text: errText(e) });
      return null;
    }
  };
  return { msg, run, clear: () => setMsg(null) };
}

export function Msg({ m }: { m: { ok: boolean; text: string } | null }) {
  if (!m) return null;
  return (
    <p role="status" className={`my-2 rounded px-3 py-2 text-sm ${m.ok ? "bg-green-50 text-green-900" : "bg-red-50 text-red-800"}`}>
      {m.text}
    </p>
  );
}

export const btn = "rounded bg-green-800 px-3 py-1 text-sm text-white hover:bg-green-900 disabled:opacity-50";
export const btn2 = "rounded bg-stone-200 px-3 py-1 text-sm hover:bg-stone-300 disabled:opacity-50";
export const btnRed = "rounded bg-red-700 px-3 py-1 text-sm text-white hover:bg-red-800 disabled:opacity-50";
export const input = "rounded border border-stone-300 px-2 py-1 text-sm";

export function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b bg-stone-50 text-xs uppercase text-stone-500">
          <tr>{head.map((h) => <th key={h} className="px-2 py-2 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y">{children}</tbody>
      </table>
    </div>
  );
}

export function Pill({ text, tone }: { text: string; tone?: "ok" | "warn" | "bad" | "idle" }) {
  const c = { ok: "bg-green-100 text-green-900", warn: "bg-amber-100 text-amber-900", bad: "bg-red-100 text-red-800", idle: "bg-stone-100 text-stone-700" }[tone ?? "idle"];
  return <span className={`rounded px-2 py-0.5 text-xs ${c}`}>{text}</span>;
}

export const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString() : "never");
export const inr = (n?: number | null) => (n == null ? "-" : "₹" + Math.round(n).toLocaleString("en-IN"));
