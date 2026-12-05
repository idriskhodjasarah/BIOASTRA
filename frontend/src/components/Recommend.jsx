import { useState } from "react";
import * as api from "../lib/api.js";
import { useAuth } from "../lib/auth.jsx";
import { usePolling } from "../hooks/usePolling.js";
import { ago, nice } from "../lib/format.js";
import { ErrorState, Spinner } from "./ui.jsx";

/** Says which surgeon is already looking after this astronaut, so two surgeons don't send conflicting advice. */
export function HandledBanner({ tasks }) {
  const { user } = useAuth();
  const open = (tasks || []).filter((t) => t.status === "open" && t.assigned_by !== "System");
  if (!open.length) return null;
  const last = [...open].sort((a, b) => new Date(b.created_at) - new Date(a.created_at))[0], mine = last.assigned_by === user.name;
  const n = open.filter((t) => t.assigned_by === last.assigned_by).length;
  return <p className={mine ? "notice" : "notice handled"} role="status">
    <b>{mine ? "You are handling this astronaut." : `${last.assigned_by} is already handling this astronaut.`}</b>{" "}
    {n} {n === 1 ? "action is" : "actions are"} waiting for the astronaut, last sent {ago(last.created_at)}.{mine ? "" : " Check with them before sending something different."}</p>;
}

/** App-generated guidance based on current readings; shown automatically without surgeon assignment. */
export function AutomaticRecommendations({ items, loading, error }) {
  const hasItems = Boolean(items?.length);
  if (!hasItems && !loading && !error) return null;
  return <section className="automaticRecommendations" aria-labelledby="auto-recs-heading">
    <h3 id="auto-recs-heading">Suggestions waiting on supplies</h3>
    <p className="muted">Available suggestions appear here as tasks automatically. These cannot be acted on until the required supplies are available.</p>
    {loading && !hasItems ? <Spinner /> : error && !hasItems ? <ErrorState message={error} /> :
      items?.map((item) => <article key={item.protocol} className="panel cm off">
        <div className="row"><b>{item.label}</b><span className="tag flow waiting">Supply unavailable</span></div>
        <p>{item.fits_reason}</p>
        <ul>{item.supplies?.length ? item.supplies.map((s) => <li key={s.item}>{nice(s.item)}: needs {s.needed}, {s.remaining} left</li>) : <li>No supplies needed</li>}</ul>
        {item.blocked_reason && <p className="muted small">{item.blocked_reason}</p>}
      </article>)}
  </section>;
}

/** Free-text recommendation from the surgeon, with the supplies it will use. */
export function WriteRecommendation({ id, onSent }) {
  const inv = usePolling(api.getInventory, 10000);
  const [open, setOpen] = useState(false), [title, setTitle] = useState(""), [text, setText] = useState(""), [qty, setQty] = useState({}), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [ok, setOk] = useState("");
  const items = inv.data || [];
  const step = (item, n, max) => setQty((q) => ({ ...q, [item]: Math.max(0, Math.min(max, (q[item] || 0) + n)) }));
  const send = async (e) => {
    e.preventDefault(); setBusy(true); setErr(""); setOk("");
    try {
      await api.sendRecommendation(id, { title, text, supplies: Object.entries(qty).filter(([, n]) => n > 0).map(([item, needed]) => ({ item, needed })) });
      setOk("Sent. It now shows on the astronaut's My day page."); setTitle(""); setText(""); setQty({}); setOpen(false); await onSent?.();
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  if (!open) return <div className="panel write"><div className="row"><div><b>Write your own recommendation</b><p className="muted small">For anything the suggestions above do not cover.</p></div><button onClick={() => setOpen(true)}>Write a recommendation</button></div>{ok && <p className="notice" role="status">{ok}</p>}</div>;
  return (
    <form className="panel write" onSubmit={send}>
      <h4>Write your own recommendation</h4>
      <label>Title<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="For example: Rest and fluids" required maxLength={80} /></label>
      <label>What should the astronaut do?<textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="Plain steps, for example: Drink 500 ml of water with one electrolyte pack, then rest for 2 hours. Report back if the dizziness continues." required /></label>
      <fieldset><legend>Supplies this will use (optional)</legend>
        {items.map((i) => <div key={i.item} className="row supplyPick"><span>{nice(i.item)} <span className="muted small">({i.remaining} left)</span></span>
          <span className="stepper"><button type="button" aria-label={`Fewer ${nice(i.item)}`} onClick={() => step(i.item, -1, i.remaining)} disabled={!qty[i.item]}>−</button><b>{qty[i.item] || 0}</b>
            <button type="button" aria-label={`More ${nice(i.item)}`} onClick={() => step(i.item, 1, i.remaining)} disabled={(qty[i.item] || 0) >= i.remaining}>+</button></span></div>)}
      </fieldset>
      {err && <p className="errText" role="alert">{err}</p>}
      <div className="row"><span className="muted small">The astronaut confirms the supplies they really used when they mark it Done.</span><span><button className="primary" disabled={busy}>Send recommendation</button> <button type="button" onClick={() => setOpen(false)}>Cancel</button></span></div>
    </form>
  );
}

/** Surgeon's own written recommendations and where they stand. */
export function WrittenList({ tasks, usage }) {
  const mine = (tasks || []).filter((t) => t.protocol === "custom");
  if (!mine.length) return null;
  return <div className="written"><h4>Written recommendations</h4>{mine.map((t) => {
    const used = (usage || []).filter((u) => u.task_id === t.id);
    return <div key={t.id} className="panel cm"><div className="row"><b>{t.label}</b><span className={`tag flow ${t.status === "open" ? "waiting" : "done"}`}>{t.status === "open" ? "Sent, waiting for astronaut" : `Done ${ago(t.done_at)}`}</span></div>
      <p>{t.how}</p><p className="muted small">Sent by {t.assigned_by} {ago(t.created_at)}.{t.status === "done" ? ` The astronaut logged: ${used.length ? used.map((u) => `${u.qty} ${nice(u.item)}`).join(", ") : "no supplies used"}. Ship stock is updated.` : ""}</p></div>; })}</div>;
}
