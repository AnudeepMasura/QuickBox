# tests/

The cross-service browser tests (Playwright) live in `frontend/e2e/`, next to the
Playwright install they need: `cd frontend && npm run build && npm run e2e`. They start
the real API and a production build of the frontend, and seed synthetic demo data
(docs/12-deployment.md, section 9). Unit tests live with each service:

- `backend/tests/`: pytest (`cd backend && uv run pytest`)
- `frontend/src/**/*.test.ts`: Vitest (`cd frontend && npm test`)
