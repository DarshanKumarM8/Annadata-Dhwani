// Owner: Darshan. FPO agent "Deals" tab: confirm payment, record pickup with weights, buyer no-show, dispute.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../lib/api";
import { useEvents } from "../../lib/ws";

export interface AgentDeal {
  id: string;
  cluster_code: number;
  crop_name: string;
  collection_point: string;
  status: string;
  qty_qtl: number;
  price_per_qtl: number;
  gross_value: number;
  platform_fee: number;
  pickup_by: string;
  payment_ref: string | null;
  buyer_name: string;
  overdue: boolean;
  created_at: string;
  picked_up_at: string | null;
  dispute_note: string | null;
  cancel_reason: string | null;
}

interface Lot {
  lot_no: number;
  listing_id: string;
  first_name: string;
  village: string;
  agreed_qtl: number;
  actual_qtl: number | null;
}

const inr = (n: number) => "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });

const CHIP: Record<string, string> = {
  CONFIRMED: "bg-sky-500/20 text-sky-300",
  PAYMENT_REPORTED: "bg-amber-500/20 text-amber-300",
  PAID: "bg-emerald-500/20 text-emerald-300",
  PICKED_UP: "bg-emerald-600/30 text-emerald-200",
  DISPUTED: "bg-rose-500/20 text-rose-300",
  CANCELLED: "bg-slate-600/40 text-slate-300",
};
const LABEL: Record<string, string> = {
  CONFIRMED: "Waiting for payment",
  PAYMENT_REPORTED: "Payment reported",
  PAID: "Paid: ready for pickup",
  PICKED_UP: "Picked up",
  DISPUTED: "Disputed",
  CANCELLED: "Cancelled",
};

function why(err: any): string {
  const code = err?.body?.error ?? err?.message ?? "ERROR";
  const map: Record<string, string> = {
    NOT_PAID: "The buyer's payment is not confirmed yet.",
    WEIGHT_OUT_OF_RANGE: "A weight is outside 0 to 110% of the listed quantity.",
    MISSING_LOT: "Enter a weight for every lot (0 if it did not arrive).",
    NOTHING_WEIGHED: "All weights are 0. Use 'Buyer did not collect' instead.",
    TOO_EARLY: "A no-show can be recorded after the pickup date.",
    PAYMENT_NOT_REPORTED: "The buyer has not reported a payment yet.",
    NOTE_REQUIRED: "Write what the problem is.",
  };
  return map[code] ?? `Something went wrong (${code}).`;
}

/** Keeps the deal lists current from WebSocket events and counts the changes you have not looked at yet. */
export function useDealsFeed(active: boolean, token: string | null) {
  const [open, setOpen] = useState<AgentDeal[]>([]);
  const [finished, setFinished] = useState<AgentDeal[]>([]);
  const [unread, setUnread] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const activeRef = useRef(active);
  activeRef.current = active;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const reload = useCallback(async () => {
    try {
      const [o, f] = await Promise.all([api.get("/api/agent/deals"), api.get("/api/agent/deals?history=true")]);
      setOpen(o.deals);
      setFinished(f.deals);
      setError(null);
    } catch (e: any) {
      setError(e?.status === 401 ? "Please log in again." : "Could not load deals.");
    }
  }, []);

  useEffect(() => {
    if (token) reload(); // after logging in (or in) load the lists
  }, [reload, token]);
  useEffect(() => {
    if (active) setUnread(0);
  }, [active]);

  const { connected } = useEvents(
    (e) => {
      if (e.type !== "deal.created" && e.type !== "deal.updated") return;
      if (!activeRef.current) setUnread((n) => n + 1);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(reload, 150); // one reload for a burst of events
    },
    reload
  );
  return { open, finished, unread, error, reload, connected };
}

function PickupPanel({ deal, onDone }: { deal: AgentDeal; onDone: () => void }) {
  const [lots, setLots] = useState<Lot[] | null>(null);
  const [w, setW] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const paid = deal.status === "PAID";

  useEffect(() => {
    api.get(`/api/agent/deals/${deal.id}`).then((d) => {
      setLots(d.lots);
      setW(Object.fromEntries(d.lots.map((l: Lot) => [l.listing_id, String(l.agreed_qtl)])));
    });
  }, [deal.id]);

  if (!lots) return <p className="text-xs text-slate-400">Loading lots…</p>;
  const total = lots.reduce((s, l) => s + (parseFloat(w[l.listing_id]) || 0), 0);
  const amount = total * deal.price_per_qtl;
  const valid = lots.every((l) => {
    const x = parseFloat(w[l.listing_id]);
    return !Number.isNaN(x) && x >= 0 && x <= l.agreed_qtl * 1.1 + 1e-9;
  });

  async function submit() {
    if (!window.confirm(`Record pickup of ${total.toFixed(2)} q (${inr(amount)})? This cannot be undone.`)) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.post(`/api/agent/deals/${deal.id}/pickup`, {
        weights: lots!.map((l) => ({ listing_id: l.listing_id, actual_qtl: parseFloat(w[l.listing_id]) })),
      });
      onDone();
    } catch (e) {
      setMsg(why(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 space-y-2 rounded-xl border border-slate-700 bg-slate-950 p-3">
      <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Weigh each lot (quintals)</p>
      {lots.map((l) => (
        <label key={l.listing_id} className="flex items-center justify-between gap-2 text-sm">
          <span className="text-slate-300">
            Lot {l.lot_no} · {l.first_name}, {l.village}
            <span className="block text-[11px] text-slate-500">listed {l.agreed_qtl} q</span>
          </span>
          <input
            inputMode="decimal"
            value={w[l.listing_id] ?? ""}
            onChange={(e) => setW({ ...w, [l.listing_id]: e.target.value })}
            className="w-20 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-right text-slate-100"
          />
        </label>
      ))}
      <div className="flex justify-between border-t border-slate-800 pt-2 text-sm">
        <span className="text-slate-400">Total</span>
        <span className="font-semibold text-slate-100">
          {total.toFixed(2)} q · {inr(amount)}
        </span>
      </div>
      {!paid && <p className="text-xs text-amber-300">Available once the payment is confirmed.</p>}
      {msg && <p className="text-xs text-rose-300">{msg}</p>}
      <button
        disabled={!paid || !valid || busy || total <= 0}
        onClick={submit}
        className="w-full rounded-xl bg-emerald-600 py-2 text-sm font-semibold text-white disabled:opacity-40"
      >
        {busy ? "Saving…" : "Record pickup"}
      </button>
    </div>
  );
}

function DealCard({ deal, reload }: { deal: AgentDeal; reload: () => void }) {
  const [pickup, setPickup] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const isOpen = ["CONFIRMED", "PAYMENT_REPORTED", "PAID"].includes(deal.status);

  async function act(path: string, body?: unknown, ask?: string) {
    if (ask && !window.confirm(ask)) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.post(`/api/agent/deals/${deal.id}/${path}`, body);
      reload();
    } catch (e) {
      setMsg(why(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2 rounded-2xl border border-slate-800 bg-slate-900 p-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-white">
            C-{deal.cluster_code} · {deal.crop_name}
          </p>
          <p className="text-xs text-slate-400">
            {deal.collection_point} · {deal.buyer_name}
          </p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${CHIP[deal.status] ?? ""}`}>
          {LABEL[deal.status] ?? deal.status}
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded-lg bg-slate-950 p-2">
          <p className="text-slate-500">Quantity</p>
          <p className="font-semibold text-slate-100">{deal.qty_qtl} q</p>
        </div>
        <div className="rounded-lg bg-slate-950 p-2">
          <p className="text-slate-500">Amount</p>
          <p className="font-semibold text-slate-100">{inr(deal.gross_value)}</p>
        </div>
        <div className="rounded-lg bg-slate-950 p-2">
          <p className="text-slate-500">Pickup by</p>
          <p className={`font-semibold ${deal.overdue ? "text-rose-300" : "text-slate-100"}`}>
            {new Date(deal.pickup_by).toLocaleDateString([], { day: "numeric", month: "short" })}
          </p>
        </div>
      </div>
      {deal.overdue && <p className="text-xs font-semibold text-rose-300">Past the pickup date and not collected.</p>}
      {deal.payment_ref && <p className="text-xs text-slate-300">Buyer's payment reference: <b>{deal.payment_ref}</b></p>}
      {deal.dispute_note && <p className="text-xs text-rose-300">Dispute: {deal.dispute_note}</p>}
      {deal.cancel_reason && <p className="text-xs text-slate-400">Cancelled: {deal.cancel_reason}</p>}
      {msg && <p className="text-xs text-rose-300">{msg}</p>}

      {deal.status === "PAYMENT_REPORTED" && (
        <button
          disabled={busy}
          onClick={() =>
            act("payment-confirmed", undefined, `Confirm that ${inr(deal.gross_value)} reached the FPO account? Reference: ${deal.payment_ref}`)
          }
          className="w-full rounded-xl bg-emerald-600 py-2 text-sm font-semibold text-white disabled:opacity-40"
        >
          Money received
        </button>
      )}
      {isOpen && (
        <>
          <button
            onClick={() => setPickup((v) => !v)}
            className="w-full rounded-xl border border-slate-700 py-2 text-sm font-semibold text-slate-200"
          >
            {pickup ? "Hide weighing" : "Weigh and record pickup"}
          </button>
          {pickup && (
            <PickupPanel
              deal={deal}
              onDone={() => {
                setPickup(false);
                reload();
              }}
            />
          )}
          <div className="flex gap-2">
            <button
              disabled={busy}
              onClick={() =>
                act("no-show", { reason: "buyer did not collect" }, "The buyer did not collect. This cancels the deal, adds a strike to the buyer and offers the grain again. Continue?")
              }
              className="flex-1 rounded-xl border border-rose-500/40 py-1.5 text-xs text-rose-300 disabled:opacity-40"
            >
              Buyer did not collect
            </button>
            <button
              disabled={busy}
              onClick={() => {
                const note = window.prompt("What is the problem with this deal?");
                if (note) act("dispute", { note });
              }}
              className="flex-1 rounded-xl border border-slate-700 py-1.5 text-xs text-slate-300 disabled:opacity-40"
            >
              Report a problem
            </button>
          </div>
        </>
      )}
    </div>
  );
}

export default function DealsTab({ open, finished, error, reload, connected }: ReturnType<typeof useDealsFeed>) {
  const [view, setView] = useState<"open" | "finished">("open");
  const list = view === "open" ? open : finished;
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          {(["open", "finished"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setView(v)}
              className={`rounded-full px-3 py-1 text-xs font-semibold ${view === v ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300"}`}
            >
              {v === "open" ? `Open (${open.length})` : `Finished (${finished.length})`}
            </button>
          ))}
        </div>
        <span className={`text-[11px] ${connected ? "text-emerald-400" : "text-amber-300"}`}>{connected ? "● live" : "○ reconnecting"}</span>
      </div>
      {error && <p className="text-sm text-rose-300">{error}</p>}
      {list.length === 0 && !error && (
        <p className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-center text-sm text-slate-400">
          {view === "open" ? "No open deals. A new deal appears here as soon as farmers confirm a buyer's bid." : "Nothing finished yet."}
        </p>
      )}
      {list.map((d) => (
        <DealCard key={d.id} deal={d} reload={reload} />
      ))}
    </div>
  );
}
