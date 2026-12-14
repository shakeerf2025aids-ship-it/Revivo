# REVIVO

REVIVO is an AI-assisted reverse-engineering and product-redesign platform. Its initial engineering MVP focuses on an L-shaped mild-steel automotive mounting bracket.

## Project layout

- `backend/` — FastAPI application, engineering services, and LangGraph workflow.
- `frontend/` — React and Vite application.
- `docs/` — Architecture, milestone roadmap, engineering rules, and environment setup guides.

## Prerequisites

- Python 3.11 (the Windows `py` launcher is supported).
- Node.js 20.19+ and npm.
- PowerShell on Windows.

## Backend setup

From the project root:

```powershell
cd backend
py -3.11 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The backend loads local settings from `backend/.env` using Pydantic Settings. Local `.env` files are git-ignored; keep API keys out of source control and use the root `.env.example` as a template.

## Frontend setup

From the project root:

```powershell
cd frontend
npm install
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `VITE_API_BASE_URL` in `frontend/.env` to the backend origin. The local example is `http://127.0.0.1:8000`.

## Run both applications

Start the backend in one PowerShell terminal:

```powershell
cd backend
.\\.venv\\Scripts\\Activate.ps1
python -m uvicorn app.main:app --reload
```

Start the frontend in a second terminal:

```powershell
cd frontend
npm run dev
```

Local URLs:

- Frontend: <http://127.0.0.1:5175> (or <http://localhost:5175>)
- Backend root: <http://127.0.0.1:8000/>
- Health check: <http://127.0.0.1:8000/health>
- API documentation: <http://127.0.0.1:8000/docs>
- Reconstruction capabilities: <http://127.0.0.1:8000/api/reconstructions/capabilities>

## COLMAP on Windows (optional for multi-view mode)

COLMAP is an optional external executable. REVIVO does not install it automatically. Follow [the Windows COLMAP setup guide](docs/windows-colmap-setup.md).

The backend setting is `COLMAP_EXECUTABLE`. It can be a command available on PATH or an explicit path to an approved `COLMAP.exe`, `.bat`, or `.cmd` launcher. The capability endpoint runs COLMAP's help command to verify that it can execute. A file merely existing on disk is not reported as an available executable.

Windows Application Control must remain enabled. If Windows blocks the official binary, stop and ask the device administrator to review and approve the exact official package using the organization's normal policy process. Do not disable or bypass application controls.

## Troubleshooting

- **Python version mismatch:** Use `py -3.11` to create the virtual environment and activate `backend\\.venv` before installing or running backend commands.
- **Backend dependency errors:** From `backend`, run `python -m pip install -r requirements.txt`.
- **Frontend dependency errors:** From `frontend`, run `npm install`.
- **Backend disconnected in the UI:** Confirm the backend is running and `frontend/.env` points to its origin. Restart Vite after changing `.env`.
- **CORS errors:** Open this frontend on `http://127.0.0.1:5175` or `http://localhost:5175`; add another local origin to `FRONTEND_ORIGINS` in `backend/.env` if needed.
- **Port already in use:** Stop the process using port 8000 or configure the server to use another port and update the frontend URL/CORS origin accordingly.

Follow [docs/development-roadmap.md](docs/development-roadmap.md) in order. Do not begin a later milestone until the preceding phase has been verified.

## Safety and evidence

Never present unknown dimensions, material grades, analysis results, or performance metrics as facts. Record each value's source and distinguish measured, calculated, estimated, and simulated results. Generated CAD scripts require explicit approval before execution.

## Configuration

Use [`.env.example`](.env.example) as a key-free template. Keep real credentials in local environment files and never commit them.
