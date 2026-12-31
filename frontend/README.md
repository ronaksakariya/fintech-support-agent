# Meridian support UI

The Next.js UI lets a demo customer view account data and chat with the support agent. The browser talks only to same-origin Next.js route handlers. Those handlers keep the backend JWT in an `HttpOnly` cookie and attach it to server-to-server API requests.

```mermaid
flowchart LR
  Browser[Browser] -->|same-origin requests and SSE| UI[Next.js UI and route handlers]
  UI -->|server-side requests with JWT| API[FastAPI support API]
  API --> Agent[Support agent]
  API --> DB[(PostgreSQL)]
```

## Run locally

Requirements: Node.js 20.9 or newer, npm, and the backend running at `http://localhost:8000`.

From the repository root, start the database and backend as described in the root README. Then, in another terminal:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. The UI route handlers use `BACKEND_URL`, which defaults to `http://localhost:8000` for local development. In Docker Compose, the frontend service gets `BACKEND_URL=http://backend:8000` from `docker-compose.yml`.

## Checks

Run the frontend checks from this directory:

```sh
npm test
npm run lint
npm run typecheck
npm run build
```

The unit tests mock HTTP and SSE responses. Browser tests also mock every `/api` request, including the streamed chat response, so they do not call Groq or write to the database:

```sh
npm run test:e2e
```

The browser suite uses Playwright Chromium. Install its browser if it is not already available:

```sh
npx playwright install chromium
```

## How the chat flow works

The account picker requests the public demo-customer list, then posts a selected ID to the server-side session route. The route obtains a backend token and stores it in an `HttpOnly`, `SameSite=Lax` cookie. The `/api/me` handler and chat proxy routes read that cookie on the server and forward authenticated requests to FastAPI. Chat replies arrive as SSE; the UI renders text and source chips as events arrive. A pending write action remains unapproved until the customer clicks **Confirm**. After the backend responds, the UI reloads `/api/me` to display the server-confirmed account state.

No backend or database changes are needed for the UI.
