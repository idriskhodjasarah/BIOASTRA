import * as M from "./mock.js";
import { getSpaceWeather, interpret } from "./spaceweather.js";

// Vitest uses the in-memory contract; development and production call the real FastAPI API.
export const USE_MOCK = import.meta.env.MODE === "test";

async function http(method, path, body) {
  const t = sessionStorage.getItem("ba_token");
  const r = await fetch("/api" + path, { method, headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body) });
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.detail || `Request failed (${r.status}).`); }
  return r.json();
}
const go = (mock, method, path, body) => (USE_MOCK ? M.wait(mock) : http(method, path, body));
const segment = (value) => encodeURIComponent(String(value));

export const login = (u, p) => go(() => M.login(u, p), "POST", "/auth/login", { username: u, password: p });
export const getCrew = () => go(M.crew, "GET", "/crew");
export const getAstronaut = (id) => go(() => M.astronaut(id), "GET", `/crew/${segment(id)}`);
export const getForecast = (id) => go(() => M.forecast(id), "GET", `/crew/${segment(id)}/forecast`);
export const getCountermeasures = (id) => go(() => M.countermeasures(id), "GET", `/crew/${segment(id)}/countermeasures`);
const me = () => { try { return JSON.parse(sessionStorage.getItem("ba_user"))?.name; } catch { return undefined; } };
export const applyCountermeasure = (id, protocol, note = "") => go(() => M.assign(id, protocol, me() || "Medical team", note), "POST", `/crew/${segment(id)}/countermeasures/apply`, { protocol, note });
export const sendRecommendation = (id, r) => go(() => M.recommend(id, r, me() || "Medical team"), "POST", `/crew/${segment(id)}/recommendations`, r);
export const getInventory = () => go(M.inventory, "GET", "/inventory");
export { getSpaceWeather };
// The link starts from the backend (or mock) and is then adjusted by live conditions: a strong flare (NOAA R3+) means blackout,
// and the DSN round-trip light time to Mars replaces the default delay.
export const getLink = async () => {
  const base = await go(M.link, "GET", "/comms/link"), sw = await getSpaceWeather(), i = interpret(sw), d = sw.dsn.value;
  const out = { ...base };
  if (d) { out.one_way_min = d.one_way_min; out.one_way_s = d.rtlt_s / 2; out.delay_source = `NASA DSN, ${d.target}`; }
  if (i.blackout) { if (out.state !== "blackout") { out.state = "blackout"; out.blackout_ends_in_min = 60; out.next_window_in_min = 60; } out.blackout_source = `NOAA radio blackout R${i.r}, end time estimated`; }
  return out;
};
export const getQueue = () => go(M.queue, "GET", "/comms/queue");
export const ackAlert = (id) => go(() => M.ack(id), "POST", `/alerts/${segment(id)}/ack`);
export const saveNotes = (id, notes) => go(() => M.saveNotes(id, notes), "PATCH", `/crew/${segment(id)}/notes`, { notes });
export const inject = (b) => go(() => M.inject(b), "POST", "/scenario/inject", b);
export const setTimeScale = (factor) => go(() => M.setFactor(factor), "POST", "/scenario/time-scale", { factor });
export const getScenario = () => go(M.scenario, "GET", "/scenario");
export const resetScenario = () => go(M.resetAll, "POST", "/scenario/reset", {});
export const getUsers = () => go(M.users, "GET", "/admin/users");
export const createUser = (u) => go(() => M.createUser(u), "POST", "/admin/users", u);
export const toggleUser = (name) => go(() => M.toggleUser(name), "POST", `/admin/users/${segment(name)}/toggle`, {});
export const getTasks = (id) => go(() => M.taskList(id), "GET", `/crew/${segment(id)}/tasks`);
export const completeTask = (taskId, used) => go(() => M.completeTask(taskId, used), "POST", `/tasks/${segment(taskId)}/complete`, { used });
export const markTaskNotDone = (taskId) => go(() => M.markTaskNotDone(taskId), "POST", `/tasks/${segment(taskId)}/not-done`, {});
export const logUse = (id, used) => go(() => M.logUse(id, used), "POST", "/supplies/use", { astronaut_id: id, used });
export const getUsage = () => go(M.usage, "GET", "/supplies/usage");
export const submitCheckin = (id, c) => go(() => M.checkin(id, c), "POST", `/crew/${segment(id)}/checkin`, c);
// Mission dashboard (staff Crew page). Mission: { day }. Cabin: { now, ranges, series } - see README.
export const getMission = () => go(M.mission, "GET", "/mission");
export const getCabin = () => go(M.cabin, "GET", "/cabin");
