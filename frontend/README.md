# BioAstra frontend (React + Vite)

    npm install
    npm run dev      # http://localhost:5173
    npm test         # Vitest + Testing Library
    npm run build    # output in dist/, served by FastAPI in production

Demo logins (password `bioastra`): `surgeon1`/`surgeon2` (medical), `admin`, and astronauts `ast01` to `ast05` (try `ast02`, `ast04`).

## Mock switch
The frontend calls FastAPI at `/api/...` in development and production (Vite proxies to port 8000 in dev; the session token is sent as `Authorization: Bearer`). Vitest automatically uses the in-memory backend in `src/lib/mock.js`, so tests never call the network. Both implementations follow the same response shapes.

## Endpoints used
POST /api/auth/login · GET /api/crew · GET /api/crew/{id} · GET /api/crew/{id}/forecast · GET /api/crew/{id}/countermeasures
POST /api/crew/{id}/countermeasures/apply  (now means: send the protocol to the astronaut as a task; stock is NOT subtracted here) · GET /api/inventory · GET /api/comms/link · GET /api/comms/queue
POST /api/alerts/{id}/ack · GET/POST /api/scenario · POST /api/scenario/inject · POST /api/scenario/time-scale · POST /api/scenario/reset

All `/api` routes require a valid session. Astronaut accounts are limited to their own profile, tasks, check-ins, and supply usage; clinical actions and alert acknowledgement require a medical or admin account; scenario controls require an admin account. The inventory, task completion, and supply log routes share the planner service so reservations and physical stock stay consistent.

## Extra fields and endpoints beyond the brief
 (tell the backend team)
- crew item: `unacked_critical` (number), `trend` (last 12 HRV values)
- crew/{id}: `baseline` {vital: [lo, hi]}; `series` points carry `hrv|hr|sleep`, `*_f` (forecast) and `*_band` ([lo, hi])
- countermeasure: `alternative` (label of an available protocol when blocked)
- inventory item: `linked` (false for iv_hydration_kits)
- PATCH /api/crew/{id}/notes · GET /api/scenario (steps with done flags, finished) · POST /api/scenario/reset
- GET/POST /api/admin/users · POST /api/admin/users/{username}/toggle

## Astronaut flow (new)
- GET /api/crew/{id}/tasks -> [{id,astronaut_id,protocol,label,how,why,supplies:[{item,needed}],status:"open|done",assigned_by,created_at}]
- POST /api/tasks/{task_id}/complete {used:[{item,qty}]} -> {removed,inventory}. Subtracts stock, writes the usage log, marks the task done. Reject qty above stock.
- POST /api/supplies/use {astronaut_id,used:[{item,qty}]} -> same, for use that has no task
- GET /api/supplies/usage -> [{id,at,astronaut_id,name,item,qty,protocol,task_id}]
- POST /api/crew/{id}/checkin {feeling,symptoms[],note}; GET /api/crew/{id} also returns `checkin` (latest or null)
- Login user object now carries `astronaut_id` for role "astronaut". The backend must only let an astronaut read their own data.
- The Done button sends the astronaut to /supplies/log?task=ID, which calls tasks/complete.

## Look and feel
- Two themes in `src/styles.css`, switched by the "Night mode" button: **Day** (light) and **Night** (dark blue). The first visit follows the device setting; after that the choice is remembered. All colours are CSS variables at the top of the file.
- Fonts (Sora and IBM Plex Sans) are bundled with `@fontsource`, so the site works fully offline. Run `npm install` after pulling to get them.
- Status is never shown by colour alone: every status has a shape (circle, triangle, square) and a text label.

## Surgeon to astronaut flow
1. Surgeon opens an astronaut. The "Recommended actions" panel lists protocols that fit the status and the supplies on board (blocked ones explain why).
2. Surgeon sends one, with an optional note. The panel shows "Sent, waiting for astronaut".
3. The astronaut sees it on My day, presses Done, and logs what was used. Stock drops by exactly that.
4. The panel shows "Done" and what the astronaut logged. The Supplies page shows the new stock and the usage log.

Contract additions: `POST /api/crew/{id}/countermeasures/apply` takes `{protocol, note?}`. Task objects carry `note` and, once finished, `done_at`. Roles are `medical`, `admin` and `astronaut` (no commander).

## Live space weather
`src/lib/spaceweather.js` reads NOAA SWPC (scales, GOES x-ray flux) and the NASA DSN Now feed directly from the browser. No key needed.
- NOAA radio blackout R3 or higher puts the link in blackout (end time is an estimate). Radiation storm S1 or higher shows a shelter note on each astronaut.
- The DSN round-trip light time to the nearest Mars spacecraft sets the one-way delay.
- Every value is cached in localStorage. If the network is down the panel shows the last saved value, or "Not available yet".
- If the browser blocks the DSN call (CORS), the dev server proxies `/dsn` to eyes.nasa.gov. In production, have FastAPI serve `/dsn/data/dsn.xml` the same way, or move these calls into the backend.
- Not connected: GOES proton flux (the feed returned data from October when I checked), K-index, Horizons, ISS, OSDR, OpenFDA.

## Written recommendations and "who is handling"
- Surgeons can write their own recommendation (title, instructions, optional supplies) on an astronaut's page. Endpoint: `POST /crew/{id}/recommendations` with `{title, text, supplies: [{item, needed}]}`. It creates a task with `protocol: "custom"`, so it follows the same Done and stock-update path as the suggested protocols. Reject `needed` above stock.
- `GET /crew` rows now carry `attending`: `null`, or `{name, open_actions, since}` = the surgeon who last sent an open action (ignore tasks sent by "System"). The roster shows "Handled by ..." and the astronaut page shows a banner. This is information only; it does not block a second surgeon.

## Mission dashboard (staff home, `/`)
Two new reads feed the top of the page. The page still works if either fails (that block shows a short message).
- `GET /mission` -> `{ day: 21 }` (mission day, counted from the start of the telemetry log).
- `GET /cabin` -> `{ now, ranges, series }`
  - `now`: `{ pressure_kpa, co2_ppm, temp_c, radiation_usv_hr, lighting }` (`lighting` is `DAY_BLUE_ENRICHED` or `NIGHT_RED_DIM`, as in the cabin dataset).
  - `ranges`: `{ pressure_kpa: [lo, hi], co2_ppm: [..], temp_c: [..], radiation_usv_hr: [..] }`, the normal range used for the Normal / High / Low word and the shaded band.
  - `series`: the last 24 hours, one point per hour, `{ h: -23..0, pressure_kpa, co2_ppm, temp_c, radiation_usv_hr }`.
- `GET /crew` rows now also carry `baseline`: `{ hr: [lo, hi], hrv: [..], temp: [..], sleep: [..], ... }` (same shape as on `/crew/{id}`), so each crew card can say Normal / High / Low for each vital.
- Distance from Earth is computed in the browser from the signal delay (live NASA DSN value when available).
- An astronaut's `file.age`, `file.blood` and `file.allergies` may be `null`; the page then shows "Not recorded".
- The astronaut page order is: information, vitals / trends / forecast, why this status, recommended actions, medical file and alerts.
