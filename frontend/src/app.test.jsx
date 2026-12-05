import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";
import { AuthProvider } from "./lib/auth.jsx";
import * as M from "./lib/mock.js";
import { byUrgency } from "./lib/format.js";
import { canOpen, homeFor } from "./lib/access.js";

const show = (path, user) => { sessionStorage.clear(); if (user) sessionStorage.setItem("ba_user", JSON.stringify(user));
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>); };
beforeEach(() => { M.reset(); vi.restoreAllMocks(); });

test("login fails with wrong password", async () => {
  show("/login"); await userEvent.type(screen.getByLabelText(/username/i), "surgeon1"); await userEvent.type(screen.getByLabelText(/password/i), "nope");
  await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/wrong username or password/i);
});
test("login succeeds and shows the crew", async () => {
  show("/login"); await userEvent.type(screen.getByLabelText(/username/i), "surgeon1"); await userEvent.type(screen.getByLabelText(/password/i), "bioastra");
  await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
  expect(await screen.findByText("Crew health")).toBeInTheDocument();
});
test("admin cannot see Acknowledge, medical can", async () => {
  const { unmount } = show("/crew/AST-02", { username: "a", name: "A", role: "admin" });
  await screen.findByText(/alert history/i);
  expect(screen.queryByRole("button", { name: /acknowledge/i })).toBeNull(); unmount();
  show("/crew/AST-02", { username: "m", name: "M", role: "medical" });
  await screen.findByText(/alert history/i);
  expect(screen.getByRole("button", { name: /acknowledge/i })).toBeInTheDocument();
});
test("non-admin visiting /scenario sees the role message", async () => {
  show("/scenario", { username: "m", name: "M", role: "medical" });
  expect(await screen.findByText(/your role can't do this/i)).toBeInTheDocument();
});
test("admin can select and start an all-crew dataset simulation", async () => {
  show("/scenario", { username: "admin", name: "System Admin", role: "admin" });
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Simulation scope" }), "dataset");
  expect(await screen.findByText(/This run targets all 5 crew members/i)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Simulate all crew" }));
  expect(screen.getByRole("button", { name: "Simulate all crew" })).toBeDisabled();
});
test("crew sorts critical first", () => {
  const s = M.crew().sort(byUrgency).map((c) => c.status); expect(s[0]).toBe("critical"); expect(s.at(-1)).toBe("nominal");
});
test("why this status lists drivers", async () => {
  show("/crew/AST-02", { username: "m", name: "M", role: "medical" });
  expect(await screen.findByText(/heart-rate variability/i)).toBeInTheDocument(); expect(screen.getByText(/-45% vs own baseline/i)).toBeInTheDocument();
});
test("exhausted countermeasure cannot be applied", () => {
  const c = M.countermeasures("AST-02").find((x) => x.protocol === "radiation_shelter");
  expect(c.available).toBe(false); expect(() => M.assign("AST-02", "radiation_shelter")).toThrow(/exhausted/);
});
test("critical packet is first in the queue", () => { expect(M.queue().queue[0].priority).toBe("critical"); });
test("scenario log advances through all steps", () => {
  const t = Date.now(); const spy = vi.spyOn(Date, "now"); spy.mockReturnValue(t);
  M.setFactor(600); M.inject({ astronaut_id: "AST-04", during_blackout: true });
  expect(M.scenario().steps.every((s) => s.done)).toBe(false);
  spy.mockReturnValue(t + 5000); const s = M.scenario();
  expect(s.steps.every((x) => x.done)).toBe(true); expect(M.queue().delivered[0].sender).toBe("AST-04");
});
test("dataset simulation changes the whole crew and acknowledges every packet", () => {
  const t = Date.now(); const spy = vi.spyOn(Date, "now"); spy.mockReturnValue(t);
  M.setFactor(600); M.inject({ scope: "dataset", during_blackout: true });
  spy.mockReturnValue(t + 5000);
  const simulation = M.scenario();
  expect(simulation).toMatchObject({ scope: "dataset", crew_count: 5, finished: true });
  expect(M.crew().every((member) => member.status === "critical")).toBe(true);
  expect(M.queue().delivered.map((packet) => packet.sender)).toEqual(expect.arrayContaining(simulation.astronaut_ids));
});

const astro = { username: "ast02", name: "Dr. Karim H.", role: "astronaut", astronaut_id: "AST-02" };
const astro04 = { username: "ast04", name: "Crew member 4", role: "astronaut", astronaut_id: "AST-04" };
test("astronaut cannot open another crew member's page", async () => {
  show("/crew/AST-01", astro); expect(await screen.findByText(/your role can't do this/i)).toBeInTheDocument();
});
test("astronaut sees tasks, and Done leads to the supply log", async () => {
  show("/me", astro); const done = await screen.findAllByRole("link", { name: /^done$/i });
  await userEvent.click(done[0]);
  expect(await screen.findByRole("heading", { name: /what did you use/i })).toBeInTheDocument();
});
test("automatic suggestions are tasks and Not done leaves inventory unchanged", async () => {
  show("/me", astro04);
  const card = (await screen.findByText("Hydration and electrolytes")).closest("article");
  const before = M.inventory().find((item) => item.item === "electrolyte_packs").remaining;
  await userEvent.click(within(card).getByRole("button", { name: /not done/i }));
  expect(await within(card).findByText("Not done")).toBeInTheDocument();
  expect(M.inventory().find((item) => item.item === "electrolyte_packs").remaining).toBe(before);
});
test("unavailable automatic suggestions explain the stock shortage", async () => {
  show("/me", astro);
  const section = await screen.findByRole("region", { name: /suggestions waiting on supplies/i });
  expect(within(section).getByText("Radiation shelter procedure")).toBeInTheDocument();
  expect(within(section).getByText(/shelter liner kits exhausted/i)).toBeInTheDocument();
});
test("completing a task subtracts the used supplies and closes the task", () => {
  const t = M.tasks("AST-02").find((x) => x.protocol === "hydration"), before = M.inventory().find((i) => i.item === "electrolyte_packs").remaining;
  M.completeTask(t.id, [{ item: "electrolyte_packs", qty: 2 }]);
  expect(M.inventory().find((i) => i.item === "electrolyte_packs").remaining).toBe(before - 2);
  expect(M.tasks("AST-02").find((x) => x.id === t.id).status).toBe("done");
  expect(M.usage()[0].qty).toBe(2);
});
test("cannot log more supplies than are in stock", () => {
  const t = M.tasks("AST-02").find((x) => x.protocol === "hydration");
  expect(() => M.completeTask(t.id, [{ item: "shelter_liner_kits", qty: 1 }])).toThrow(/only 0/i);
});
test("medical sends a protocol to the astronaut as a task", () => {
  M.assign("AST-04", "hydration"); expect(M.tasks("AST-04").some((x) => x.protocol === "hydration" && x.status === "open")).toBe(true);
});

test("signing in as a surgeon after visiting /scenario lands on the crew list, not a forbidden page", async () => {
  sessionStorage.clear();
  render(<MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/scenario" } }]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  await userEvent.type(screen.getByLabelText(/username/i), "surgeon1"); await userEvent.type(screen.getByLabelText(/password/i), "bioastra");
  await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
  expect(await screen.findByText("Crew health")).toBeInTheDocument(); expect(screen.queryByText(/your role can't do this/i)).toBeNull();
});
test("signing in as an astronaut lands on My day", async () => {
  sessionStorage.clear();
  render(<MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/scenario" } }]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  await userEvent.type(screen.getByLabelText(/username/i), "ast02"); await userEvent.type(screen.getByLabelText(/password/i), "bioastra");
  await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
  expect(await screen.findByText(/hello, dr\. karim/i)).toBeInTheDocument();
});
test("each role only gets pages it can open", () => {
  expect(canOpen("medical", "/scenario")).toBe(false); expect(canOpen("admin", "/scenario")).toBe(true);
  expect(canOpen("astronaut", "/")).toBe(false); expect(canOpen("astronaut", "/supplies/log")).toBe(true);
  expect(homeFor("astronaut")).toBe("/me"); expect(homeFor("medical")).toBe("/");
});
test("a sent protocol carries the surgeon's note to the astronaut", () => {
  M.assign("AST-04", "hydration", "Flight Surgeon 1", "Before your next sleep period.");
  const t = M.tasks("AST-04").find((x) => x.protocol === "hydration");
  expect(t.note).toBe("Before your next sleep period."); expect(t.assigned_by).toBe("Flight Surgeon 1");
});

test("surgeon sees that the other surgeon is already handling the astronaut", async () => {
  show("/crew/AST-02", { username: "surgeon1", name: "Flight Surgeon 1", role: "medical" });
  expect(await screen.findByText(/Flight Surgeon 2 is already handling this astronaut/i)).toBeInTheDocument();
});
test("roster shows who handles each astronaut", async () => {
  show("/", { username: "surgeon1", name: "Flight Surgeon 1", role: "medical" });
  expect(await screen.findByText(/Handled by Flight Surgeon 2, 3 open/i)).toBeInTheDocument();
  expect(screen.getByText(/You are handling, 1 open/i)).toBeInTheDocument();
});
test("a written recommendation reaches the astronaut and checks stock", async () => {
  show("/crew/AST-04", { username: "surgeon1", name: "Flight Surgeon 1", role: "medical" });
  await userEvent.click(await screen.findByRole("button", { name: /write a recommendation/i }));
  await userEvent.type(screen.getByLabelText(/^title/i), "Rest and fluids");
  await userEvent.type(screen.getByLabelText(/what should the astronaut do/i), "Drink water and rest for two hours.");
  await userEvent.click(screen.getAllByRole("button", { name: /more electrolyte packs/i })[0]);
  await userEvent.click(screen.getByRole("button", { name: /send recommendation/i }));
  expect(await screen.findByText(/It now shows on the astronaut's My day page/i)).toBeInTheDocument();
  const t = M.tasks("AST-04").find((x) => x.protocol === "custom");
  expect(t).toMatchObject({ label: "Rest and fluids", how: "Drink water and rest for two hours.", assigned_by: "Flight Surgeon 1", supplies: [{ item: "electrolyte_packs", needed: 1 }] });
  expect(() => M.recommend("AST-04", { title: "x", text: "y", supplies: [{ item: "electrolyte_packs", needed: 99 }] })).toThrow(/Only 6/);
});

test("dashboard shows mission, cabin and crew cards with the most urgent first", async () => {
  show("/", { username: "m", name: "M", role: "medical" });
  expect(await screen.findByText("Mission dashboard")).toBeInTheDocument();
  expect(screen.getByText("Crew health")).toBeInTheDocument();
  expect(screen.getByText("Distance from Earth")).toBeInTheDocument();
  expect(screen.getByText("Mission day")).toBeInTheDocument();
  expect(await screen.findByText("Cabin environment")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /pressure/i })).toBeInTheDocument();
  const cards = screen.getAllByRole("article").map((c) => c.getAttribute("aria-label"));
  expect(cards).toHaveLength(5);
  expect(cards[0]).toMatch(/Critical/); expect(cards[1]).toMatch(/Advisory/); expect(cards.at(-1)).toMatch(/Nominal/);
});
test("crew cards mark each vital against the astronaut's own range, with a word and not only colour", async () => {
  show("/", { username: "m", name: "M", role: "medical" });
  const card = await screen.findByRole("article", { name: /Dr\. Karim H\., Critical/ });
  expect(card).toHaveTextContent(/Heart rate/); expect(card).toHaveTextContent(/High/); expect(card).toHaveTextContent(/Low/);
  expect(card).toHaveTextContent(/critical alert not acknowledged/i);
});
test("the dashboard keeps the search and the status filter", async () => {
  show("/", { username: "m", name: "M", role: "medical" });
  await userEvent.type(await screen.findByLabelText(/search/i), "karim");
  expect(screen.getAllByRole("article")).toHaveLength(1);
  await userEvent.clear(screen.getByLabelText(/search/i));
  await userEvent.click(screen.getByRole("button", { name: /advisory/i }));
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByRole("article")).toHaveAccessibleName(/Advisory/);
});
test("cabin readings can be charted one at a time", async () => {
  show("/", { username: "m", name: "M", role: "medical" });
  const t = await screen.findByRole("button", { name: /temperature/i });
  await userEvent.click(t); expect(t).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("img", { name: /temperature, last 24 hours/i })).toBeInTheDocument();
});
test("on an astronaut page the vitals come before the recommended actions", async () => {
  show("/crew/AST-02", { username: "m", name: "M", role: "medical" });
  const vitals = await screen.findByText("Heart rate"), why = screen.getByText("Why this status"), actions = await screen.findByText("Recommended actions");
  expect(vitals.compareDocumentPosition(why) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(why.compareDocumentPosition(actions) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByText(/medical file and alerts/i).compareDocumentPosition(actions) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
});
test("astronaut information shows every field, and says so when one is not recorded", async () => {
  show("/crew/AST-02", { username: "m", name: "M", role: "medical" });
  const info = await screen.findByLabelText(/astronaut information/i);
  expect(info).toHaveTextContent("AST-02"); expect(info).toHaveTextContent("38"); expect(info).toHaveTextContent("A+");
  expect(screen.getByText(/Allergies: Penicillin/)).toBeInTheDocument();
  expect(screen.getByText("Mission Physician")).toBeInTheDocument();
});
test("missing age, blood type or allergies read Not recorded", async () => {
  vi.spyOn(M, "astronaut").mockImplementation(() => ({ ...M.crew()[0], file: { age: null, blood: null, allergies: null, notes: "" }, drivers: [], alerts: [], series: [], baseline: M.crew()[0].baseline }));
  show("/crew/AST-01", { username: "m", name: "M", role: "medical" });
  const info = await screen.findByLabelText(/astronaut information/i);
  expect(info.textContent.match(/Not recorded/g)).toHaveLength(2);
  expect(screen.getByText(/Allergies: Not recorded/)).toBeInTheDocument();
});
