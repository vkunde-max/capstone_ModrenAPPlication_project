# NetPulse Evidence

## Screenshots

- `dashboard-desktop.png`: populated inventory dashboard at desktop width.
- `dashboard-mobile.png`: responsive dashboard at mobile width.
- `api-docs.png`: FastAPI Swagger documentation.
- `devices-list.png`: `GET /devices` JSON response.
- `devices-offline-filter.png`: `GET /devices?status=offline` JSON response.

## Verification

- Seed run 1: inserted 15 devices, skipped 0.
- Seed run 2: inserted 0 devices, skipped 15.
- Persisted inventory after seeding: 20 total, 12 online, 8 offline.
- `python -m pytest -q`: 70 passed; one existing Starlette/httpx deprecation warning.
- `npm run build`: passed.
- `npm run lint`: passed.
- Browser verification: dashboard displayed all 20 devices and matching summary counts. API ran on port 8001 because another Uvicorn service occupied port 8000; the Vite proxy defaults to port 8000 and supports `NETPULSE_API_TARGET` for overrides.
