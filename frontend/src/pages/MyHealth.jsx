import { useState } from "react";
import { useLocation } from "react-router-dom";
import * as api from "../lib/api.js";
import { useAuth } from "../lib/auth.jsx";
import { PLAIN } from "../lib/format.js";
import { useAsync } from "../hooks/useAsync.js";
import { usePolling } from "../hooks/usePolling.js";
import { ErrorState, Spinner, StatusBadge } from "../components/ui.jsx";
import Numbers from "../components/Numbers.jsx";
import { AutomaticRecommendations } from "../components/Recommend.jsx";
import { TaskCard } from "../components/TaskCard.jsx";

const SYMPTOMS = ["Headache", "Nausea", "Dizzy", "Poor sleep", "Muscle pain", "Short of breath"];

export default function MyHealth() {
  const { user } = useAuth(), loc = useLocation(), id = user.astronaut_id;
  const a = useAsync(() => api.getAstronaut(id), [id]);
  const t = usePolling(() => api.getTasks(id), 8000, [id]);
  const recommendations = usePolling(() => api.getCountermeasures(id), 8000, [id]);
  const [feel, setFeel] = useState(""), [sym, setSym] = useState([]), [note, setNote] = useState(""), [sent, setSent] = useState(false);
  const [taskActionError, setTaskActionError] = useState(""), [busyTask, setBusyTask] = useState("");
  if (a.loading && !a.data) return <Spinner />;
  if (a.error && !a.data) return <ErrorState message={a.error} onRetry={a.reload} />;
  const d = a.data, [word, line] = PLAIN[d.status], tasks = t.data || [];
  const automaticTasks = tasks.filter((task) => task.is_recommendation), assignedTasks = tasks.filter((task) => !task.is_recommendation);
  const automaticOpen = automaticTasks.filter((task) => task.status === "open"), assignedOpen = assignedTasks.filter((task) => task.status === "open");
  const blockedRecommendations = recommendations.data?.filter((item) => !item.available);
  const toggle = (s) => setSym(sym.includes(s) ? sym.filter((x) => x !== s) : [...sym, s]);
  const send = async (e) => { e.preventDefault(); await api.submitCheckin(id, { feeling: feel, symptoms: sym, note }); setSent(true); };
  const markNotDone = async (taskId) => {
    setTaskActionError(""); setBusyTask(taskId);
    try { await api.markTaskNotDone(taskId); await Promise.all([t.reload(), recommendations.reload()]); }
    catch (error) { setTaskActionError(error.message); }
    finally { setBusyTask(""); }
  };
  return (
    <section className="me">
      {loc.state?.notice && <p className="notice" role="status">{loc.state.notice}</p>}
      <h2>Hello, {d.name}</h2>
      <div className={`panel today ${d.status}`}>
        <div className="row"><h3>Your health today: {word}</h3><StatusBadge status={d.status} /></div>
        <p>{line}</p>
        {d.drivers.length > 0 && <ul>{d.drivers.map((x) => <li key={x.name}>{x.name} is {x.delta_pct < 0 ? "lower" : "higher"} than your usual ({Math.abs(x.delta_pct)}%).</li>)}</ul>}
      </div>

      <AutomaticRecommendations items={blockedRecommendations} loading={recommendations.loading} error={recommendations.error} />

      <section aria-labelledby="automatic-tasks-heading">
        <h3 id="automatic-tasks-heading">Recommendations from your readings ({automaticOpen.length} to respond)</h3>
        <p className="muted">Available suggestions appear here as tasks. Mark each Done or Not done; when done, log what you actually used so ship stock stays accurate.</p>
        {automaticTasks.length === 0 ? <p className="muted">No active app-generated recommendations for your current readings.</p> :
          automaticTasks.map((task) => <TaskCard key={task.id} task={task} onNotDone={markNotDone} busy={busyTask === task.id} />)}
      </section>

      {taskActionError && <p className="errText" role="alert">{taskActionError}</p>}
      <h3>Your tasks ({assignedOpen.length} to do)</h3>
      {assignedTasks.length === 0 && <p className="muted">Nothing else to do right now. Check back later.</p>}
      {assignedTasks.map((task) => <TaskCard key={task.id} task={task} onNotDone={markNotDone} busy={busyTask === task.id} />)}

      <h3>Your numbers</h3>
      <Numbers vitals={d.vitals} baseline={d.baseline} series={d.series} />

      <h3>Daily check-in</h3>
      {sent ? <p className="notice" role="status">Sent to the medical team. Thank you.</p> :
        <form className="panel" onSubmit={send}>
          <fieldset><legend>How do you feel?</legend>{["Good", "Tired", "Unwell"].map((f) => <label key={f} className="opt"><input type="radio" name="feel" required checked={feel === f} onChange={() => setFeel(f)} /> {f}</label>)}</fieldset>
          <fieldset><legend>Anything bothering you?</legend>{SYMPTOMS.map((s) => <label key={s} className="opt"><input type="checkbox" checked={sym.includes(s)} onChange={() => toggle(s)} /> {s}</label>)}</fieldset>
          <label>Anything else to tell the medical team?<textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <button className="primary">Send check-in</button></form>}
    </section>
  );
}
