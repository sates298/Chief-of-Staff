# Chief of Staff

A read-only Daily Brief scaffold: a Polish React interface and a placeholder FastAPI service. The normal screen contains empty states; an explicitly labeled sample view demonstrates the complete layout. It does not connect accounts, synchronize data, generate briefings, or store user information. The selected theme is saved in browser local storage.

## Daily Brief layout

All seven sections remain on one manually scrolled page: AI summary, four overview metrics, timeline and tasks side by side, attention and messages below, then changes since morning across the full width. Narrow screens stack the cards.

The task panel separates `Na dziś`, `Jeśli będzie okazja`, and `Nadchodzące`. Optional and future groups start collapsed. A project filter scopes the task groups, and each project name has a consistent text color in light and dark themes. Status, deadline, explicit daily plans, and CoS suggestions remain separate presentation details. There are no task completion or editing controls.

Use **Pokaż przykład** or append `?demo=1` to the UI URL to inspect illustrative tasks, calendar events, messages, and changes. The sample banner distinguishes these fixtures from connected information. Return to the normal view with the provided control. Project filtering is available in the sample view; no source data is connected in normal mode.

## Run with Docker Compose

```sh
docker compose up --build -d
docker compose ps
```

Open http://localhost:8080. The frontend and API bind to loopback only. Override occupied ports with `FRONTEND_PORT` and `BACKEND_PORT`, for example `FRONTEND_PORT=8081 BACKEND_PORT=8001 docker compose up --build -d`.

```sh
curl http://localhost:8000/api/health
curl http://localhost:8080/api/health
docker compose logs
docker compose down
```

Both health requests should return `{"status":"ok"}`. The frontend status indicates API reachability, not data synchronization.

## Local development and checks

Use Node.js 22.12+ and Python 3.11+. In separate terminals:

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

```sh
cd frontend
npm ci
npm run dev
```

Vite serves the UI at the URL it prints and proxies `/api` to port 8000. Verify the scaffold with:

```sh
cd frontend
npm run typecheck
npm run build
```

```sh
docker compose config -q
```

See [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), [open questions](docs/OPEN_QUESTIONS.md), [the scaffold plan](docs/SCAFFOLD_PLAN.md), and [verification results and previews](docs/VERIFICATION.md). The verification record includes the isolated review instance command using ports 18080 and 18000. [HANDOFF.md](HANDOFF.md) retains the broader product context.
