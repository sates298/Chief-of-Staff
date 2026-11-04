# Architecture

## Implemented

The browser renders a static React/TypeScript application. Polish UI copy lives in `frontend/src/copy.ts`. It checks `/api/health` on the same origin; Vite proxies this route during development and nginx proxies it to FastAPI in Compose. The API exposes a single health endpoint. Theme preference is held in browser local storage; there is no application data storage, provider access, or AI processing. Compose publishes both services on loopback.

Frontend presentation shapes live in `frontend/src/brief.ts`; illustrative sample content lives separately in `frontend/src/sample.ts`. The normal view has no source data. An explicit `?demo=1` sample view exercises the same section and task components, including local project filtering and optional/future disclosures. These presentation types are not provider contracts, and sample content does not imply synchronization or inference. Project text color is shared across task and other section labels.

## Direction, not yet implemented

Keep external acquisition, normalization, synchronization, business rules, AI analysis and presentation separate. Add provider interfaces and adapters when the first integration makes their requirements concrete. Data synchronization and briefing generation are distinct processes. Security and failure isolation need design alongside actual integrations; this scaffold makes no claims about either.
