# Netpulse API

## Run

From the project directory, create and activate a virtual environment, install dependencies, and start Uvicorn:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`, with interactive documentation at `http://127.0.0.1:8000/docs`. Device and alert records are persisted in `netpulse.db` in the working directory. Creating a device assigns a numeric `device_id`, which is returned in the response.

## Dashboard

Start the API in a terminal from the project directory, then start the React dashboard in another terminal:

```bash
cd frontend
npm install
npm run build
npm run dev
```

Vite serves the dashboard at the local URL it prints (normally `http://localhost:5173`). Requests to `/devices` are proxied to the API at `http://127.0.0.1:8000`. If the API must use another port, set `NETPULSE_API_TARGET` when starting Vite, for example `NETPULSE_API_TARGET=http://127.0.0.1:8001 npm run dev -- --port 5174`.

Run the tests with:

```bash
python -m pytest -q
```

## Logging

Application events are JSON objects. For example:

```json
{"event":"device_status_changed","level":"info","timestamp":"2026-11-30T10:25:38Z","request_id":"lab-trace-401","device_id":5}
```

`request_id` correlates events for an HTTP request; the middleware accepts a safe `X-Request-ID` or generates one, and returns it in the response header. `device_id` identifies a persisted device and is independent of the request. Reusing a request ID across requests groups their events together.

INFO records successful operations and request completion. WARNING records handled device errors such as missing or duplicate IDs. ERROR records unexpected exceptions with a sanitized stack trace. Completion events include the method, route template or path without the query string, status code, and elapsed time in milliseconds.

Do not log request bodies, passwords, tokens, personal data, connection URLs, or nested sensitive structures. Redaction of top-level `password`, `token`, `api_key`, `authorization`, and `secret` fields is a last-resort safety net, not a substitute for safe logging; nested values are not redacted. Uvicorn may separately log access URLs or full tracebacks for re-raised exceptions, so avoid putting secrets in URLs or exception messages.

## Runtime

Uvicorn is the ASGI server, and FastAPI is the ASGI application. ASGI supports async endpoints such as the simulated probe. The probe performs a synchronous SQLAlchemy lookup before awaiting its simulation, which can block the event loop; this is a small-lab trade-off. In production, use a synchronous `def` route for synchronous database work or an async database driver. Older WSGI interfaces are synchronous and do not provide the same native async request handling.