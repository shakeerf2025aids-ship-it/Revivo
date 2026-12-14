# RIVIVO

RIVIVO is an AI-assisted reverse-engineering and product-redesign platform. Its initial engineering MVP focuses on an L-shaped mild-steel automotive mounting bracket.

## Project layout

- `backend/` — FastAPI application, engineering services, and LangGraph workflow.
- `frontend/` — React and Vite application.
- `docs/` — Architecture, API reference ([docs/api.md](docs/api.md)), milestone roadmap, and engineering rules.

## Prerequisites

- Python 3.11 (the Windows `py` launcher is supported).
- Node.js 20.19+ and npm.
- PowerShell on Windows.

## Backend setup

From the project root:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The backend loads local settings from `backend/.env` using Pydantic Settings. Local `.env` files are git-ignored; keep any API keys out of source control and use `.env.example` as a template.

Optional Phase 4 / 5.3 environment variables in `backend/.env`:

- `GOOGLE_API_KEY=` — Gemini API key for product image analysis (`/api/products/analyze`).
- `GEMINI_MODEL=gemini-3.5-flash-lite` — Configurable Gemini model name.
- `COLMAP_EXECUTABLE=colmap` — Path to an approved COLMAP executable or Windows `.bat`/`.cmd` launcher (e.g. `C:\Tools\COLMAP\COLMAP.bat`).
- `COLMAP_TIMEOUT_SECONDS=300` — Per-stage timeout applied to COLMAP execution.
- `COLMAP_USE_GPU=false` — Default CPU-only SIFT flags (`use_gpu 0`); note standard upstream COLMAP `patch_match_stereo` still requires CUDA unless compiled with CPU support.
- `PRESERVE_MULTIVIEW_INTERMEDIATES=true` — Retain `colmap_work` debugging artifacts until cleaned via `DELETE /api/reconstructions/{id}/intermediates`.
- `DENSE_OUTLIER_STD_RATIO=2.5` and `DENSE_VOXEL_DOWNSAMPLE_SIZE=0.0` — Configurable point-cloud outlier filtering and optional voxel downsampling defaults.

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
.\.venv\Scripts\Activate.ps1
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
- API documentation: <http://127.0.0.1:8000/docs> and [docs/api.md](docs/api.md)

## Testing

Backend unit tests (uses mocked Gemini and mocked COLMAP execution; never fabricates real photogrammetry or AI results):

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
```

Frontend unit checks and production build:

```powershell
cd frontend
npm test
npm run build
```

Note on multi-view photogrammetry: COLMAP execution (`Mode B`) validates actual CLI execution (`COLMAP.bat` / `.cmd` / `.exe`), checks CUDA GPU and `patch_match_stereo` compatibility, enforces timeouts, parses `images.txt`/`images.bin` for registered view counts, fails on zero registered images, supports dense MVS stages (`image_undistorter`, `patch_match_stereo`, `stereo_fusion`), preserves unmodified raw point clouds alongside filtered clouds, supports pure-CPU SciPy 3D Delaunay alpha-shape surface meshing or COLMAP `poisson_mesher` with topology validation (`normals`, `connected_components`, `is_watertight`), supports user-supplied physical scale calibration (`POST /api/reconstructions/{id}/calibrate`), performs pre-CAD geometry & dimensional validation (`POST /api/reconstructions/{id}/validate` with ReportLab PDF export), and separates real photogrammetry telemetry from synthetic test fixtures. Real physical-photo photogrammetry requires an approved COLMAP binary installed on the host.

The workspace header health indicator checks the actual `/health` response. Vite is pinned to port 5175 to avoid conflicting with services already using 5173 or 5174. Both `localhost` and `127.0.0.1` origins on ports 5173, 5174, and 5175 are allowed by the local backend CORS configuration.

## Troubleshooting

- **Python version mismatch:** Use `py -3.11` to create the virtual environment and activate `backend\.venv` before installing or running backend commands.
- **Backend dependency errors:** From `backend`, run `python -m pip install -r requirements.txt`.
- **Frontend dependency errors:** From `frontend`, run `npm install`.
- **Backend disconnected in the UI:** Confirm the backend is running and `frontend/.env` points to its origin. Restart Vite after changing `.env`.
- **CORS errors:** Open this frontend on `http://127.0.0.1:5175` or `http://localhost:5175`; add another local origin to `FRONTEND_ORIGINS` in `backend/.env` if needed.
- **Port already in use:** Stop the process using port 8000 or 5173, or configure the server to use another port and update the frontend URL/CORS origin accordingly.

Follow [docs/development-roadmap.md](docs/development-roadmap.md) in order. Do not begin a later milestone until the preceding phase has been verified.

## Safety and evidence

Never present unknown dimensions, material grades, analysis results, or performance metrics as facts. Record each value's source and distinguish measured, calculated, estimated, and simulated results. Generated CAD scripts require explicit approval before execution.

## Configuration

Use [`.env.example`](.env.example) as a key-free template. Keep real credentials in local environment files and never commit them.
