// Owner: Darshan. FPO agent "Helper" tab (D4.1): farmers who asked for help.
//   Claim -> Call (masked bridge, 2-digit code shown once) -> Enter listing for the farmer (the farmer confirms it by phone) -> Resolve.
// The farmer's phone number is never sent to this screen.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, API_BASE, ApiError, getToken } from "../../lib/api";
import { useEvents } from "../../lib/ws";

export interface Ticket {
  id: string;
  village: string;
  pin?: string | null;
  has_recording?: boolean;
  first_name: string;
  reason: "IVR_FAIL_3" | "UNKNOWN_CALLER" | "HELP_KEY" | "UNLISTED_CROP";
  status: "OPEN" | "ASSIGNED";
  waiting_s: number;
  mine: boolean;
  claimed: boolean;
  code_used: boolean;
  code_expired: boolean;
  needs_review: boolean;
  review_note: string | null;
  can_list: boolean;
  proxy: { listing_id: string; crop_code: string; qty_qtl: number; ask_price: number; status: string } | null;
}
interface Crop { code: string; name: string; max_qtl: number; min_price: number; max_price: number }

const REASON: Record<string, string> = {
  IVR_FAIL_3: "Three failed calls",
  UNKNOWN_CALLER: "Number not registered",
  UNLISTED_CROP: "Crop not in the menu",
  HELP_KEY: "Pressed 0 for a helper",
};
const PROXY: Record<string, string> = {
  PENDING_CONFIRM: "Waiting for the farmer to confirm by phone",
  ACTIVE: "Farmer confirmed: the lot is live",
  WITHDRAWN: "Farmer said it was not correct",
  EXPIRED: "Not confirmed in 48 hours",
};
const REVIEW: Record<string, string> = {
  FARMER_DECLINED: "The farmer declined the listing you entered. Call them again to find out why.",
  FARMER_NOT_REACHED: "We could not reach the farmer to confirm the listing.",
  NOT_CONFIRMED_IN_48H: "The farmer did not confirm the listing within 48 hours.",
};
const REASONS: [string, string][] = [
  ["HELPED", "Helped on the phone"],
  ["LISTING_ENTERED", "Listing entered and confirmed"],
  ["NO_ANSWER", "Farmer did not answer"],
  ["WRONG_NUMBER", "Wrong number"],
  ["NOT_A_FARMER", "Not a farmer"],
  ["OTHER", "Other"],
];
const ERR: Record<string, string> = {
  CODE_USED: "The code was already shown and the call already started.",
  CODE_EXPIRED: "The code has expired (24 hours). Resolve this ticket; the farmer can call again.",
  NOT_CLAIMED: "Claim the ticket first.",
  ALREADY_CLAIMED: "Another agent claimed it.",
  CALL_FAILED: "The call could not be placed. Try again.",
  NO_CONSENT: "This farmer has not accepted the terms yet. Ask them to call in and press 1 at the consent question.",
  NO_FARMER: "This caller is not a registered farmer.",
  ALREADY_LISTED: "The farmer already has a live listing for this crop.",
  BAD_QTY: "Quantity is outside the allowed range for this crop.",
  BAD_PRICE: "Price is outside the allowed range for this crop.",
  BAD_NUMBER: "Use whole numbers only: the phone reads them back to the farmer.",
  BAD_CROP: "Choose a crop.",
};
const say = (e: unknown) =>
  e instanceof ApiError ? ERR[e.body?.error] ?? e.body?.message ?? e.body?.error ?? `Error ${e.status}` : "Could not reach the server.";
const waited = (s: number) => (s < 90 ? `${s}s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`);

/** Keeps the queue current from `task.created` events and counts the changes you have not looked at yet. */
export function useHelperFeed(active: boolean, token: string | null) {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [unread, setUnread] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const activeRef = useRef(active);
  activeRef.current = active;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const reload = useCallback(async () => {
    try {
      const r = await api.get("/api/agent/tasks");
      setTickets(r.tickets);
      setError(null);
    } catch (e: any) {
      setError(e?.status === 401 ? "Please log in again." : "Could not load the queue.");
    }
  }, []);
  useEffect(() => {
    if (token) reload();
  }, [reload, token]);
  useEffect(() => {
    if (active) setUnread(0);
  }, [active]);
  useEvents(
    (e) => {
      if (e.type !== "task.created" || e.payload?.kind !== "TRIAGE") return;
      if (!activeRef.current) setUnread((n) => n + 1);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(reload, 150);
    },
    reload
  );
  return { tickets, unread, error, reload };
}

function ListingForm({ t, onDone }: { t: Ticket; onDone: () => void }) {
  const [crops, setCrops] = useState<Crop[]>([]);
  const [crop, setCrop] = useState("");
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get("/api/agent/crops").then((r) => setCrops(r.crops));
  }, []);
  const c = crops.find((x) => x.code === crop);

  async function send() {
    setBusy(true);
    try {
      await api.post(`/api/agent/triage/${t.id}/proxy-listing`, { crop_code: crop, qty_qtl: Number(qty), ask_price: Number(price) });
      setMsg({ ok: true, text: "Saved. The farmer will get a call to confirm. Nothing is listed until they press 1." });
      onDone();
    } catch (e) {
      setMsg({ ok: false, text: say(e) });
    }
    setBusy(false);
  }
  return (
    <div className="mt-2 space-y-2 rounded-xl bg-slate-900/60 p-3">
      <p className="text-xs text-slate-300">Enter exactly what the farmer told you. The phone reads these back and the farmer must press 1.</p>
      <select value={crop} onChange={(e) => setCrop(e.target.value)} className="w-full rounded-lg bg-slate-800 p-2 text-sm">
        <option value="">Crop…</option>
        {crops.map((x) => (
          <option key={x.code} value={x.code}>{x.name}</option>
        ))}
      </select>
      <div className="flex gap-2">
        <input inputMode="numeric" placeholder={c ? `Quintals (1–${c.max_qtl})` : "Quintals"} value={qty}
          onChange={(e) => setQty(e.target.value.replace(/\D/g, ""))} className="w-1/2 rounded-lg bg-slate-800 p-2 text-sm" />
        <input inputMode="numeric" placeholder={c ? `₹ per quintal (${c.min_price}–${c.max_price})` : "₹ per quintal"} value={price}
          onChange={(e) => setPrice(e.target.value.replace(/\D/g, ""))} className="w-1/2 rounded-lg bg-slate-800 p-2 text-sm" />
      </div>
      <button disabled={busy || !crop || !qty || !price} onClick={send}
        className="w-full rounded-lg bg-emerald-600 py-2 text-sm font-semibold disabled:opacity-40">Send to farmer for confirmation</button>
      {msg && <p className={`text-xs ${msg.ok ? "text-emerald-300" : "text-rose-300"}`}>{msg.text}</p>}
    </div>
  );
}

/** The crop name the farmer spoke, fetched with the agent's sign-in (the file is not public). */
function Recording({ id }: { id: string }) {
  const [url, setUrl] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  async function load() {
    try {
      const res = await fetch(`${API_BASE}/api/agent/triage/${id}/recording`, { headers: { Authorization: `Bearer ${getToken()}` } });
      if (!res.ok) throw new Error();
      setFailed(false);
      setUrl(URL.createObjectURL(await res.blob()));
    } catch {
      setFailed(true);
    }
  }

  if (url) return <audio className="mt-2 w-full" src={url} controls autoPlay />;
  return (
    <div className="mt-2">
      <button type="button" className="rounded-lg bg-slate-600 px-3 py-2 text-sm font-semibold" onClick={load}>▶ Hear the crop name</button>
      {failed && <p className="mt-1 text-xs text-rose-300">The recording could not be loaded.</p>}
    </div>
  );
}

function Card({ t, onChanged }: { t: Ticket; onChanged: () => void }) {
  const [code, setCode] = useState<{ code: string; mode: string } | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [panel, setPanel] = useState<"" | "list" | "resolve">("");
  const [reason, setReason] = useState("HELPED");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  async function act(path: string, body?: unknown, then?: (r: any) => void) {
    setBusy(true);
    try {
      const r = await api.post(`/api/agent/triage/${t.id}/${path}`, body);
      then?.(r);
      onChanged();
    } catch (e) {
      setNote({ ok: false, text: say(e) });
    }
    setBusy(false);
  }
  const btn = "rounded-lg px-3 py-2 text-sm font-semibold disabled:opacity-40";
  return (
    <li className="rounded-2xl bg-slate-800 p-4 shadow">
      <div className="flex items-start justify-between">
        <div>
          <p className="font-semibold">{t.first_name} · {t.village}{t.pin ? ` · PIN ${t.pin}` : ""}</p>
          <p className="text-xs text-slate-400">{REASON[t.reason] ?? t.reason} · waiting {waited(t.waiting_s)}</p>
        </div>
        {t.claimed && <span className={`rounded-full px-2 py-0.5 text-[11px] ${t.mine ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-600/40 text-slate-300"}`}>{t.mine ? "Yours" : "Taken"}</span>}
      </div>

      {t.has_recording && (t.mine ? <Recording id={t.id} /> : <p className="mt-2 text-xs text-slate-400">Claim to hear the crop name they said.</p>)}

      {t.needs_review && (
        <p className="mt-2 rounded-lg bg-amber-500/15 p-2 text-xs text-amber-200">{REVIEW[t.review_note ?? ""] ?? "Needs your attention."}</p>
      )}
      {t.proxy && <p className="mt-2 text-xs text-slate-300">Listing: {t.proxy.qty_qtl} q {t.proxy.crop_code} at ₹{t.proxy.ask_price}. {PROXY[t.proxy.status] ?? t.proxy.status}</p>}

      {code && (
        <div className="mt-2 rounded-lg bg-sky-500/15 p-3 text-center">
          <p className="text-xs text-sky-200">Tell the farmer this code when they answer (shown only once)</p>
          <p className="text-3xl font-bold tracking-widest">{code.code}</p>
          {code.mode === "simulated" ? (
            <p className="mt-1 text-xs text-amber-300">Simulator: no real phone is ringing.</p>
          ) : (
            <p className="mt-1 text-xs text-sky-200">Your phone is ringing. The farmer sees only the platform number.</p>
          )}
        </div>
      )}

      {!t.claimed && (
        <button disabled={busy} className={`${btn} mt-3 w-full bg-emerald-600`} onClick={() => act("claim")}>Claim</button>
      )}
      {t.mine && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button disabled={busy || t.code_used || t.code_expired} className={`${btn} bg-sky-600`}
            onClick={() => act("bridge", undefined, (r) => setCode({ code: r.verbal_code, mode: r.mode }))}>
            {t.code_used ? "Called" : "Call"}
          </button>
          <button disabled={busy || !t.can_list || (t.proxy?.status === "PENDING_CONFIRM")} className={`${btn} bg-slate-600`}
            onClick={() => setPanel(panel === "list" ? "" : "list")}>Enter listing for farmer</button>
          <button disabled={busy} className={`${btn} bg-slate-700`} onClick={() => setPanel(panel === "resolve" ? "" : "resolve")}>Resolve</button>
        </div>
      )}
      {t.mine && t.code_expired && !t.code_used && <p className="mt-2 text-xs text-slate-400">The code expired. Resolve this ticket; the farmer can call again.</p>}

      {panel === "list" && <ListingForm t={t} onDone={() => { setPanel(""); onChanged(); }} />}
      {panel === "resolve" && (
        <div className="mt-2 space-y-2 rounded-xl bg-slate-900/60 p-3">
          <select value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-lg bg-slate-800 p-2 text-sm">
            {REASONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input placeholder="Note (optional)" maxLength={300} value={text} onChange={(e) => setText(e.target.value)} className="w-full rounded-lg bg-slate-800 p-2 text-sm" />
          {t.proxy?.status === "PENDING_CONFIRM" && <p className="text-xs text-amber-300">The listing still waiting for the farmer will be cancelled.</p>}
          <button disabled={busy} className={`${btn} w-full bg-emerald-600`} onClick={() => act("resolve", { reason, note: text })}>Close ticket</button>
        </div>
      )}
      {note && <p className={`mt-2 text-xs ${note.ok ? "text-emerald-300" : "text-rose-300"}`}>{note.text}</p>}
    </li>
  );
}

export default function HelperTab({ tickets, error, reload }: ReturnType<typeof useHelperFeed>) {
  return (
    <section className="space-y-3 p-4">
      <h2 className="text-lg font-bold">Farmers asking for help</h2>
      {error && <p className="text-sm text-rose-300">{error}</p>}
      {!error && tickets.length === 0 && <p className="text-sm text-slate-400">No one is waiting. New requests appear here by themselves.</p>}
      <ul className="space-y-3">
        {tickets.map((t) => <Card key={t.id} t={t} onChanged={reload} />)}
      </ul>
    </section>
  );
}
