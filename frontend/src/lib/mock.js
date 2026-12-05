// In-memory fake backend. Same shapes as the future API (plus a few extras listed in the README).
const clone = (x) => JSON.parse(JSON.stringify(x));
export const wait = (fn) => new Promise((res, rej) => setTimeout(() => { try { res(clone(fn())); } catch (e) { rej(e); } }, 120));
const BASE = { hr:[62,5], hrv:[56,8], spo2:[97.5,1.5], temp:[36.7,.3], sys:[118,8], dia:[76,6], sleep:[7,.8], dose:[1,.5] };
const iso = (min=0) => new Date(Date.now()-min*60000).toISOString();
const mk = (id,name,role,status,drift,v,file,drivers,alerts=[]) => ({ id,name,role,status,drift,
  vitals:{hr:v[0],hrv:v[1],spo2:v[2],temp:v[3],sys:v[4],dia:v[5],sleep:v[6],dose:v[7]}, updated_at:iso(1), file, drivers, alerts });
const STEPS = ["Drift detected","Status changed to Critical","Biomarker drivers shown","Supplies verified","Protocol recommended",
  "Critical packet queued","Packet jumped ahead of routine queue","Link reopened","Acknowledgement received"];
const PROTO = [
  { protocol:"rest_shift", label:"Work/rest schedule shift", needs:[], for:["advisory","critical"], why:"Sleep debt is building. Moving the work block restores sleep." },
  { protocol:"hydration", label:"Hydration and electrolytes", needs:[["electrolyte_packs",2]], for:["advisory","critical"], why:"Higher resting heart rate with lower HRV fits fluid stress." },
  { protocol:"lighting", label:"Cabin lighting adjustment", needs:[["light_panels",1]], for:["advisory","critical"], why:"Light timing helps re-anchor a disrupted circadian rhythm." },
  { protocol:"radiation_shelter", label:"Radiation shelter procedure", needs:[["shelter_liner_kits",1]], for:["critical"], why:"Cumulative dose is above this astronaut's baseline." },
];
const HOW = { rest_shift:"Move your work block about 2 hours later today and keep your sleep area quiet and dark for a full night.",
  hydration:"Drink water with one electrolyte pack. Repeat in 4 hours.", lighting:"Switch your cabin to warm, dim light 2 hours before sleep.",
  radiation_shelter:"Move to the shielded area and stay there until the crew is told to leave." };
let TID = 1;
const mkTask = (astronaut_id, protocol, by = "System", note = "") => { const p = PROTO.find((x) => x.protocol === protocol);
  return { id:`T-${TID++}`, astronaut_id, protocol, label:p.label, how:HOW[protocol], why:p.why, supplies:p.needs.map(([item,needed])=>({item,needed})), status:"open", assigned_by:by, note, is_recommendation:false, not_done_at:null, created_at:iso(30) }; };
let S, FACTOR = 1;
export function reset() {
  TID = 1;
  FACTOR = 1;
  S = { scenario:null, dup:3, checkins:[],
    tasks:[mkTask("AST-02","rest_shift","Flight Surgeon 2"),mkTask("AST-02","hydration","Flight Surgeon 2"),mkTask("AST-02","lighting","Flight Surgeon 2"),mkTask("AST-04","rest_shift","Flight Surgeon 1")],
    usage:[{id:"U-1",at:iso(300),astronaut_id:"AST-01",name:"Crew member 1",item:"electrolyte_packs",qty:2,protocol:"hydration",task_id:null}],
    crew:[
      mk("AST-01","Crew member 1","Commander","nominal",.4,[62,58,98,36.7,118,76,7.2,.9],{age:41,blood:"O+",allergies:"None",notes:"No active issues."},[]),
      mk("AST-02","Dr. Karim H.","Mission Physician","critical",3.8,[74,31,96,37.3,124,80,4.9,1.2],{age:38,blood:"A+",allergies:"Penicillin",notes:"Drift since day 16. Monitor closely."},
        [{name:"Heart-rate variability",note:"Down vs personal baseline",delta_pct:-45},{name:"Resting heart rate",note:"Up vs personal baseline",delta_pct:19},{name:"Sleep duration",note:"Sleep debt of 11 h over 5 days",delta_pct:-30}],
        [{id:"AL-102",level:"critical",created_at:iso(50),acked_by:null},{id:"AL-099",level:"advisory",created_at:iso(1500),acked_by:"Flight Surgeon 2"}]),
      mk("AST-03","Crew member 3","Engineer","nominal",.7,[66,52,98,36.6,121,78,6.8,.9],{age:35,blood:"B+",allergies:"None",notes:""},[]),
      mk("AST-04","Crew member 4","Pilot","advisory",1.9,[70,44,97,36.8,122,79,5.8,1],{age:44,blood:"AB+",allergies:"None",notes:"Short sleep this week."},
        [{name:"Sleep duration",note:"Under baseline 3 nights running",delta_pct:-17}],[{id:"AL-101",level:"advisory",created_at:iso(300),acked_by:null}]),
      mk("AST-05","Crew member 5","Scientist","nominal",.5,[64,56,98,36.6,117,74,7,.9],{age:33,blood:"O-",allergies:"None",notes:""},[]),
    ],
    inv:[{item:"electrolyte_packs",remaining:6,total:20,linked:true},{item:"light_panels",remaining:8,total:8,linked:true},
         {item:"shelter_liner_kits",remaining:0,total:4,linked:true},{item:"iv_hydration_kits",remaining:3,total:3,linked:false}],
    link:{ blackout:true, until:Date.now()+95*60000 },
    queue:[
      {id:"P-2050",priority:"critical",sender:"AST-02",created_at:iso(12),status:"queued",attempts:0},
      ...["AST-01","AST-03","CABIN","AST-04","AST-05","CABIN"].map((s,i)=>({id:`P-20${41+i}`,priority:"routine",sender:s,created_at:iso(60-i*8),status:i===2?"resent":"queued",attempts:i===2?2:0}))],
    delivered:[{id:"P-2030",priority:"routine",sender:"AST-01",created_at:iso(400),status:"acked",attempts:1},{id:"P-2031",priority:"routine",sender:"CABIN",created_at:iso(390),status:"acked",attempts:1}],
    users:[{username:"surgeon1",password:"bioastra",name:"Flight Surgeon 1",role:"medical",active:true},{username:"surgeon2",password:"bioastra",name:"Flight Surgeon 2",role:"medical",active:true},
           {username:"admin",password:"bioastra",name:"System Admin",role:"admin",active:true}],
  };
  S.users.push(...S.crew.map((c) => ({ username:c.id.toLowerCase().replace("-",""), password:"bioastra", name:c.name, role:"astronaut", astronaut_id:c.id, active:true })));
}
reset();
const find = (id) => { const a = S.crew.find((c) => c.id === id); if (!a) throw new Error(`No astronaut with ID ${id}.`); return a; };
const sev = (a) => ({critical:1,advisory:.4,nominal:0}[a.status]);
function series(a) {
  const i = S.crew.indexOf(a), pts = [];
  for (let h=-72; h<=48; h+=2) {
    const p = { h }, day = Math.sin(h/24*2*Math.PI), ramp = sev(a) && h>-36 ? (h+36)/84 : 0;
    for (const v of ["hrv","hr","sleep"]) {
      const [c,w] = BASE[v], dir = v==="hr" ? 1 : -1, ctr = c + day*w*.3;
      const val = +(ctr + dir*sev(a)*ramp*w*2.2 + Math.sin(h*1.7+i)*w*.12).toFixed(1);
      if (h<=0) p[v]=val; if (h>=0) p[`${v}_f`]=val;
      p[`${v}_band`] = [+(ctr-w).toFixed(1), +(ctr+w).toFixed(1)];
    }
    pts.push(p);
  }
  return pts;
}
export const login = (u,p) => { const a = S.users.find((x)=>x.username===u&&x.password===p&&x.active);
  if (!a) throw new Error("Wrong username or password."); return { token:"mock-"+u, user:{username:a.username,name:a.name,role:a.role,astronaut_id:a.astronaut_id} }; };
const baselineOf = (idx) => Object.fromEntries(Object.entries(BASE).map(([k,[c,w]]) => [k,[+(c+idx*(k==="hr"?1:0)-w).toFixed(1), +(c+idx*(k==="hr"?1:0)+w).toFixed(1)]]));
export const crew = () => S.crew.map((a, idx) => ({ attending:attending(a.id), id:a.id,name:a.name,role:a.role,status:a.status,drift:a.drift,vitals:a.vitals,updated_at:a.updated_at,
  baseline:baselineOf(idx),
  unacked_critical:a.alerts.filter((x)=>x.level==="critical"&&!x.acked_by).length,
  trend:series(a).filter((p)=>p.h<=0).slice(-12).map((p)=>p.hrv) }));
export const astronaut = (id) => { const a = find(id), idx = S.crew.indexOf(a);
  return { ...a, baseline:baselineOf(idx), series:series(a), checkin:S.checkins.filter((c)=>c.astronaut_id===id).at(-1)||null }; };
// Mission and cabin dashboard data. The real backend builds the same shapes from the cabin dataset.
export const mission = () => ({ day: 21 });
export const cabin = () => {
  const ranges = { pressure_kpa:[100.8,101.8], co2_ppm:[1580,2620], temp_c:[20.6,22.4], radiation_usv_hr:[0,30] };
  const point = (h) => ({ h, pressure_kpa:+(101.3+Math.sin(h*.9)*.12).toFixed(2), co2_ppm:Math.round(2100+Math.sin(h/24*2*Math.PI)*320+Math.sin(h*1.7)*40),
    temp_c:+(21.5+Math.sin(h/24*2*Math.PI+1)*.35).toFixed(1), radiation_usv_hr:+(18.6+Math.sin(h*1.3)*.8).toFixed(1) });
  const series = Array.from({ length: 24 }, (_, i) => point(i - 23)), { h, ...now } = series.at(-1);
  return { now:{ ...now, lighting:"NIGHT_RED_DIM" }, ranges, series };
};
export const forecast = (id) => { const a = find(id), base = {nominal:8,advisory:35,critical:70}[a.status], slope = {nominal:.02,advisory:.25,critical:.5}[a.status];
  const points = []; for (let h=0; h<=48; h+=4) { const r = Math.min(100, base+slope*h), s = 6+h*.2; points.push({ h, risk:+r.toFixed(0), lo:Math.max(0,+(r-s).toFixed(0)), hi:Math.min(100,+(r+s).toFixed(0)) }); }
  const peak = points[points.length-1];
  return { points, peak_risk:peak.risk, peak_in_hours:48, explanation: a.status==="nominal"
    ? "Vitals track this astronaut's own baseline. No upward risk expected in the next 48 hours."
    : `Resting heart rate is trending up while HRV and sleep fall. If nothing changes, risk reaches about ${peak.risk}% within 48 hours.` }; };
export const inventory = () => S.inv;
const inv = (item) => S.inv.find((x)=>x.item===item);
const REPEAT_HOURS = { rest_shift:24, hydration:12, lighting:24, radiation_shelter:24 };
const coolingDown = (id, protocol) => {
  const recent = S.tasks.filter((task)=>task.astronaut_id===id&&task.protocol===protocol&&["done","not_done"].includes(task.status))
    .map((task)=>task.status==="done"?task.done_at:task.not_done_at).filter(Boolean).map(Date.parse);
  if (!recent.length) return false;
  return Date.now() < Math.max(...recent) + REPEAT_HOURS[protocol] * 3600000;
};
export const countermeasures = (id) => { const a = find(id);
  const list = PROTO.filter((p)=>p.for.includes(a.status)
    && !S.tasks.some((task)=>task.astronaut_id===id&&task.protocol===p.protocol&&task.status==="open")
    && !coolingDown(id,p.protocol)).map((p) => { const supplies = p.needs.map(([item,needed])=>({item,needed,remaining:inv(item).remaining}));
    const bad = supplies.find((s)=>s.remaining<s.needed);
    return { protocol:p.protocol,label:p.label,fits_reason:p.why,supplies,available:!bad,blocked_reason:bad?`${bad.item.replace(/_/g," ")} exhausted: ${bad.remaining} left, ${bad.needed} needed.`:null }; });
  const alt = list.find((c)=>c.available);
  return list.map((c)=> c.available ? c : { ...c, alternative: alt?.label ?? null }); };
export const assign = (id,protocol,by="Medical team",note="") => { const c = countermeasures(id).find((x)=>x.protocol===protocol);
  if (!c) throw new Error("That protocol does not fit this astronaut's status.");
  if (!c.available) throw new Error(c.blocked_reason);
  if (S.tasks.some((t)=>t.astronaut_id===id&&t.protocol===protocol&&t.status==="open")) throw new Error("This protocol is already waiting for the astronaut.");
  S.tasks.push(mkTask(id,protocol,by,note)); return { ok:true }; };
export const recommend = (id, { title, text, supplies = [] }, by = "Medical team") => { find(id);
  if (!String(title || "").trim() || !String(text || "").trim()) throw new Error("Write a title and what the astronaut should do.");
  for (const s of supplies) { const i = inv(s.item); if (!i) throw new Error(`Unknown supply ${s.item}.`); if (s.needed > i.remaining) throw new Error(`Only ${i.remaining} ${s.item.replace(/_/g," ")} left. You asked for ${s.needed}.`); }
  S.tasks.push({ id:`T-${TID++}`, astronaut_id:id, protocol:"custom", label:title.trim(), how:text.trim(), why:"Written by the surgeon.", supplies:supplies.filter((s)=>s.needed>0), status:"open", assigned_by:by, note:"", created_at:iso() }); return { ok:true }; };
export const attending = (id) => { const open = S.tasks.filter((t)=>t.astronaut_id===id&&t.status==="open"&&t.assigned_by!=="System");
  if (!open.length) return null; const last = [...open].sort((a,b)=>new Date(b.created_at)-new Date(a.created_at))[0];
  return { name:last.assigned_by, open_actions:open.filter((t)=>t.assigned_by===last.assigned_by).length, since:last.created_at }; };
export const tasks = (id) => S.tasks.filter((t)=>t.astronaut_id===id).sort((a,b)=>(a.status==="open"?0:1)-(b.status==="open"?0:1));
export const taskList = (id) => {
  let user;
  try { user = JSON.parse(sessionStorage.getItem("ba_user")); } catch {}
  if (user?.role === "astronaut" && user.astronaut_id === id) {
    countermeasures(id).filter((recommendation)=>recommendation.available).forEach((recommendation) => {
      const task = mkTask(id, recommendation.protocol, "System");
      task.is_recommendation = true;
      task.why = recommendation.fits_reason;
      S.tasks.push(task);
    });
  }
  return tasks(id);
};
const takeStock = (used, astronaut_id, protocol=null, task_id=null) => { const items = used.filter((u)=>u.qty>0);
  for (const u of items) { const i = inv(u.item); if (!i) throw new Error(`Unknown supply ${u.item}.`);
    if (u.qty>i.remaining) throw new Error(`Only ${i.remaining} ${u.item.replace(/_/g," ")} left. You entered ${u.qty}.`); }
  const who = find(astronaut_id).name;
  items.forEach((u)=>{ inv(u.item).remaining -= u.qty; S.usage.unshift({ id:"U-"+Date.now()+u.item, at:iso(), astronaut_id, name:who, item:u.item, qty:u.qty, protocol, task_id }); });
  return { removed:items, inventory:S.inv }; };
export const completeTask = (taskId, used=[]) => { const t = S.tasks.find((x)=>x.id===taskId);
  if (!t) throw new Error("Task not found."); if (t.status!=="open") throw new Error("This task is already closed.");
  const r = takeStock(used, t.astronaut_id, t.protocol, t.id); t.status="done"; t.done_at=iso(); return r; };
export const markTaskNotDone = (taskId) => { const task = S.tasks.find((item)=>item.id===taskId);
  if (!task) throw new Error("Task not found.");
  if (task.status!=="open") throw new Error("This task is already closed.");
  task.status="not_done";
  task.not_done_at=iso();
  return { task_id:task.id, status:task.status };
};
export const logUse = (astronaut_id, used) => takeStock(used, astronaut_id);
export const usage = () => S.usage;
export const checkin = (id, c) => { S.checkins.push({ astronaut_id:id, at:iso(), ...c }); return { ok:true }; };
export const link = () => { const L = S.link, ends = Math.max(0,Math.ceil((L.until-Date.now())/60000));
  return L.blackout && ends>0 ? {state:"blackout",one_way_min:22,next_window_in_min:ends,blackout_ends_in_min:ends} : {state:"delayed",one_way_min:22,next_window_in_min:0,blackout_ends_in_min:null}; };
export const queue = () => ({ queue:[...S.queue].sort((a,b)=>(a.priority==="critical"?0:1)-(b.priority==="critical"?0:1)||new Date(a.created_at)-new Date(b.created_at)), delivered:S.delivered, dropped_duplicates:S.dup });
export const ack = (id) => { for (const a of S.crew) { const al = a.alerts.find((x)=>x.id===id); if (al) { let n = "A surgeon"; try { n = JSON.parse(sessionStorage.getItem("ba_user")).name; } catch {} al.acked_by = n; al.acked_at = iso(); return al; } }
  throw new Error("Alert not found."); };
export const saveNotes = (id,notes) => { find(id).file.notes = notes; return { ok:true }; };
export const users = () => S.users.map(({password,...u})=>u);
export const createUser = (u) => { if (S.users.some((x)=>x.username===u.username)) throw new Error("That username is taken."); S.users.push({...u,active:true}); return users(); };
export const toggleUser = (username) => { const u = S.users.find((x)=>x.username===username); u.active = !u.active; return users(); };
// Scenario: sim-time thresholds (seconds) for each step; the clock runs at FACTOR x.
const tick = () => { const sc = S.scenario; if (!sc) return; const now = Date.now(); sc.sim += (now-sc.last)/1000*FACTOR; sc.last = now; };
export const setFactor = (f) => { tick(); FACTOR = f; return { factor:f }; };
export const inject = ({ scope = "single", astronaut_id, during_blackout }) => {
  const astronaut_ids = scope === "dataset" ? S.crew.map((member) => member.id) : [astronaut_id];
  astronaut_ids.forEach(find);
  S.scenario = { id:"SC-"+Date.now(), astronaut_id:astronaut_ids[0], astronaut_ids, scope, during_blackout, sim:0, last:Date.now(), flags:{} };
  if (during_blackout) S.link = { blackout:true, until:Date.now()+60*60000 };
  return { scenario_id:S.scenario.id, scope, crew_count:astronaut_ids.length };
};
export const scenario = () => { const sc = S.scenario; if (!sc) return { running:false, steps:STEPS.map((label)=>({label,done:false})), finished:false, factor:FACTOR };
  tick(); const T = [2,4,6,8,10,12,14, sc.during_blackout?30:16, sc.during_blackout?34:20];
  const done = T.filter((t)=>sc.sim>=t).length, targets = (sc.astronaut_ids || [sc.astronaut_id]).map(find);
  if (done>=2 && !sc.flags.st) { sc.flags.st = 1; targets.forEach((a) => {
    a.status="critical"; a.drift=4.2; a.vitals={...a.vitals,hr:a.vitals.hr+14,hrv:Math.round(a.vitals.hrv*.55),sleep:4.6};
    a.drivers=[{name:"Heart-rate variability",note:"Down vs personal baseline",delta_pct:-42},{name:"Resting heart rate",note:"Up vs personal baseline",delta_pct:17},{name:"Sleep duration",note:"Sleep debt rising",delta_pct:-31}];
    a.alerts.unshift({id:"AL-"+Date.now()+"-"+a.id,level:"critical",created_at:iso(),acked_by:null});
  }); }
  if (done>=5 && !sc.flags.tk) { sc.flags.tk = 1; targets.forEach((a) => ["rest_shift","hydration"].forEach((p)=>{ if (!S.tasks.some((t)=>t.astronaut_id===a.id&&t.protocol===p&&t.status==="open")) S.tasks.push(mkTask(a.id,p)); })); }
  if (done>=6 && !sc.flags.pks) { sc.flags.pks = targets.map((a,index) => { const id = `P-${9000+Math.floor(Math.random()*999)}-${index}`; S.queue.push({id,priority:"critical",sender:a.id,created_at:iso(),status:"queued",attempts:0}); return id; }); }
  if (done>=8) S.link.blackout = false;
  if (done>=9 && !sc.flags.ak) { sc.flags.ak = 1; sc.flags.pks.forEach((id) => { const i = S.queue.findIndex((x)=>x.id===id); if (i>=0) S.delivered.unshift({...S.queue.splice(i,1)[0],status:"acked",attempts:1}); }); }
  return { running:done<STEPS.length, scope:sc.scope, astronaut_ids:sc.astronaut_ids, crew_count:sc.astronaut_ids.length, steps:STEPS.map((label,i)=>({label,done:i<done})), finished:done===STEPS.length, factor:FACTOR, sim:Math.round(sc.sim) }; };
export const resetAll = () => { reset(); return { ok:true }; };
