# tests/

Cross-service end-to-end tests (Playwright), added once there are user flows to
drive (Phase 8+). Unit tests live with each service:

- `backend/tests/`: pytest (`cd backend && uv run pytest`)
- `frontend/src/**/*.test.ts`: Vitest (`cd frontend && npm test`)
