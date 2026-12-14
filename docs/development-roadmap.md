# Development Roadmap

Implement one milestone at a time and verify it before continuing.

## Phase 0 — Project scaffold

- Create and verify the modular repository structure.
- Add project documentation and secret-safe configuration templates.
- Configure runtime environments only after the scaffold is verified.

## Phase 1 — Foundation test

- Set up Python 3.11 backend and the initial lightweight dependencies.
- Set up React/Vite frontend and its selected Tailwind integration.
- Add a minimal FastAPI application with `GET /health`.
- Connect the frontend to the backend health endpoint.
- Independently test both applications and verify browser-to-backend communication.

## Phase 2 — Application milestones

1. Recreate the RIVIVO landing page from the supplied reference.
2. Recreate the engineering workspace from the supplied reference.
3. Connect navigation and workspace routing.
4. Implement product image and 3D scan upload.
5. Implement the Gemini-based Engineering Intelligence Agent.
6. Implement the structured LangGraph workflow.
7. Implement geometry and dimensional analysis.
8. Implement mounting-bracket redesign recommendations.
9. Implement parameterized OpenSCAD generation.
10. Implement 3D rendering and STL export.
11. Implement engineering validation and benchmarking.
12. Implement PDF engineering report generation.
13. Perform end-to-end testing.

Do not skip or combine milestones unless the project owner changes the sequence.

## Deferred engineering tools

Do not install heavyweight geometry, photogrammetry, CAD, or simulation tools during initial setup. Evaluate and install them only when their corresponding milestone requires them.

## Completion reporting

At the end of each phase, report completed work, files created or changed, commands run, test evidence, errors and fixes, limitations, and the exact next action. Claim success only for work that was actually executed and verified.
