import { useEffect, useState } from "react";
import * as api from "../lib/api.js";
import { getActiveDataset, importDataset, restoreBundledDataset } from "../lib/datasetApi.js";
import { useAsync } from "../hooks/useAsync.js";
import { usePolling } from "../hooks/usePolling.js";
import { LinkChip } from "../components/Cards.jsx";

const formatDate = (value) => value ? new Date(value).toLocaleString() : "—";

export default function Scenario() {
  const crew = useAsync(api.getCrew, []), link = usePolling(api.getLink, 2000);
  const dataset = useAsync(getActiveDataset, []);
  const [id, setId] = useState("AST-04"), [scope, setScope] = useState("single"), [blackout, setB] = useState(true), [factor, setF] = useState(10), [running, setRun] = useState(false), [sc, setSc] = useState(null), [err, setErr] = useState("");
  const [file, setFile] = useState(null), [datasetBusy, setDatasetBusy] = useState(false), [datasetMessage, setDatasetMessage] = useState("");

  useEffect(() => {
    const people = crew.data || [];
    if (people.length && !people.some((person) => person.id === id)) setId(people[0].id);
  }, [crew.data, id]);

  useEffect(() => { if (!running) return undefined;
    const t = setInterval(async () => { try { const s = await api.getScenario(); setSc(s); if (s.finished) setRun(false); } catch (e) { setErr(e.message); } }, 600);
    return () => clearInterval(t); }, [running]);
  const start = async () => { setErr(""); try { await api.setTimeScale(factor); await api.inject({ scope, astronaut_id: scope === "single" ? id : null, pattern: "hr_up_hrv_down_sleep_loss", during_blackout: blackout }); setRun(true); setSc(await api.getScenario()); } catch (e) { setErr(e.message); } };
  const reset = async () => { await api.resetScenario(); setRun(false); setSc(null); crew.reload(); };
  const pick = async (f) => { setF(f); if (running) await api.setTimeScale(f); };

  const refreshSelectedDataset = async (nextDataset) => {
    setRun(false);
    setSc(null);
    setDatasetMessage(`${nextDataset.crew_count} crew · ${nextDataset.rows.toLocaleString()} readings now drive the health replay.`);
    await Promise.all([dataset.reload(), crew.reload()]);
    if (nextDataset.crew_ids?.length) setId(nextDataset.crew_ids[0]);
  };
  const submitDataset = async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!file) return;
    setDatasetBusy(true);
    setDatasetMessage("");
    try {
      const nextDataset = await importDataset(file);
      await refreshSelectedDataset(nextDataset);
      setFile(null);
      form.reset();
    } catch (error) {
      setDatasetMessage(error.message || "The dataset could not be imported.");
    } finally {
      setDatasetBusy(false);
    }
  };
  const restoreDataset = async () => {
    setDatasetBusy(true);
    setDatasetMessage("");
    try {
      const nextDataset = await restoreBundledDataset();
      await refreshSelectedDataset(nextDataset);
    } catch (error) {
      setDatasetMessage(error.message || "The bundled dataset could not be restored.");
    } finally {
      setDatasetBusy(false);
    }
  };

  const active = dataset.data;
  return (
    <section className="scenario">
      <h2>Emergency simulation</h2>
      <p className="notice">The active biometrics dataset supplies the crew roster, latest readings, personal baselines, and health replay. Simulations can target one astronaut or every member of the active dataset while the communications blackout and DTN response are simulated.</p>

      <div className="panel ctl" aria-labelledby="dataset-heading">
        <div>
          <h3 id="dataset-heading">Simulation dataset</h3>
          <p className="muted">Active source: <strong>{active?.source === "upload" ? "Jury supplied" : "Bundled challenge"}</strong> · {active?.filename || "Loading dataset…"}</p>
          {active && <p className="muted small">{active.rows.toLocaleString()} telemetry rows · {active.crew_count} crew · {formatDate(active.start)} to {formatDate(active.end)}</p>}
        </div>
        <form onSubmit={submitDataset} className="dataset-form">
          <label htmlFor="biometrics-file">Load a crew biometrics CSV
            <input id="biometrics-file" type="file" accept=".csv,text/csv" onChange={(event) => setFile(event.target.files?.[0] || null)} disabled={datasetBusy || running} />
          </label>
          <p className="muted small">Required columns: crew_id, timestamp or ts_utc, heart_rate_bpm, hrv_rmssd_ms, bp_systolic_mmhg, spo2_pct, core_temp_c, sleep_hours_last_24h. crew_name, bp_diastolic_mmhg, and cumulative_rad_msv are optional.</p>
          <div className="row">
            <button type="submit" className="primary" disabled={!file || datasetBusy || running}>{datasetBusy ? "Loading dataset…" : "Use this dataset"}</button>
            <button type="button" onClick={restoreDataset} disabled={datasetBusy || running || active?.source !== "upload"}>Restore bundled dataset</button>
          </div>
        </form>
        {datasetMessage && <p className={datasetMessage.includes("could not") || datasetMessage.includes("Missing") || datasetMessage.includes("CSV") ? "errText" : "notice"} role="status">{datasetMessage}</p>}
        {dataset.error && <p className="errText" role="alert">{dataset.error}</p>}
      </div>

      <p className="notice">Demo and testing tool. Run the acute health-drift scenario for one astronaut or for every crew member in the active dataset. The selected CSV supplies the crew roster and health replay; the scenario layers a simulated worsening pattern over the selected crew while communications and DTN response are simulated.</p>
      <div className="panel ctl">
        <label>Simulation scope<select aria-label="Simulation scope" value={scope} onChange={(e) => setScope(e.target.value)} disabled={running}>
          <option value="single">One astronaut</option>
          <option value="dataset">All crew in active dataset ({active?.crew_count ?? 0})</option>
        </select></label>
        {scope === "single" && <label>Astronaut<select value={id} onChange={(e) => setId(e.target.value)} disabled={running}>{(crew.data || []).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.id})</option>)}</select></label>}
        {scope === "dataset" && <p className="muted">This run targets all {active?.crew_count ?? 0} crew members in {active?.filename || "the active dataset"}.</p>}
        <label className="check"><input type="checkbox" checked={blackout} onChange={(e) => setB(e.target.checked)} disabled={running} /> Inject during a communications blackout</label>
        <div role="group" aria-label="Time speed"><span className="muted">Time speed </span>
          {[1, 10, 60, 600].map((f) => <button key={f} className={factor === f ? "on" : ""} aria-pressed={factor === f} onClick={() => pick(f)}>{f}x</button>)}</div>
        <div className="row"><span><button className="primary" onClick={start} disabled={running || !crew.data?.length}>{scope === "dataset" ? "Simulate all crew" : "Inject drift"}</button> <button onClick={reset}>Reset demo</button></span><LinkChip link={link.data} /></div>
        {err && <p className="errText" role="alert">{err}</p>}
      </div>
      <ol className="plain steps" aria-live="polite">{(sc?.steps || []).map((s, i) => <li key={s.label} className={s.done ? "done" : ""}><span aria-hidden="true">{s.done ? "✔" : i + 1}</span> {s.label}<span className="muted">{s.done ? " Done" : " Waiting"}</span></li>)}</ol>
      {!sc && <p className="muted">Choose a crew member and press Inject drift to start. Use Reset demo to clear the current run.</p>}
      {sc?.finished && <p className="notice">The critical alert {sc.scope === "dataset" ? `for all ${sc.crew_count} crew members` : "for the selected astronaut"} reached Earth and was acknowledged.</p>}
    </section>
  );
}
