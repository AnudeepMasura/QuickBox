# RescueFlow AI: frontend

Next.js 16 (App Router, Cache Components) + TypeScript (strict) + Tailwind CSS v4 + shadcn/ui.

See the [root README](../README.md) for setup, and the [project CLAUDE.md](../CLAUDE.md)
for conventions.

```bash
cp .env.example .env.local   # BACKEND_URL, APP_ENV
npm install
npm run dev                  # http://localhost:3000
npm test                     # Vitest unit tests
npm run lint
npm run typecheck
```

> **Windows:** run `npm test` from PowerShell or cmd. Launching Vitest from Git Bash loads
> its runner twice (POSIX vs Windows path spellings) and every suite fails with
> "Vitest failed to find the current suite".

## Layout

| Path | Purpose |
|---|---|
| `src/app/` | Routes (App Router). `page.tsx` is the temporary Phase 0 status page. |
| `src/components/layout/` | Site shell: header, footer. |
| `src/components/status/` | Backend/environment status cards. |
| `src/components/ui/` | shadcn/ui primitives (generated: `npx shadcn@latest add <name>`). |
| `src/lib/api/` | Typed backend API client (`client.ts`) and per-endpoint modules. |
| `src/lib/config.ts` | Server-side runtime config (`BACKEND_URL`, `APP_ENV`), validated. |
