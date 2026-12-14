# Architecture

## System overview

RIVIVO is organized as a React/Vite frontend and a Python/FastAPI backend. The frontend will own the landing page, engineering workspace, CAD editor, model viewer, benchmarking views, and assistant interface. The backend will expose versioned API routes and coordinate engineering services and agents.

## Backend boundaries

- `app/api/` contains HTTP routes and request/response integration.
- `app/schemas/` defines typed API and engineering data contracts.
- `app/agents/` contains focused product and engineering intelligence tasks.
- `app/graph/` owns shared workflow state, nodes, and LangGraph orchestration.
- `app/services/` integrates external models and file, mesh, CAD, simulation, and report operations.
- `app/core/` centralizes configuration, logging, and security.
- `storage/` holds local uploads and generated artifacts; it is not source control.

## Frontend boundaries

- `src/pages/` contains route-level screens.
- `src/components/` separates shared UI from landing, workspace, editor, viewer, benchmarking, and assistant features.
- `src/services/` contains API integration.
- `src/hooks/`, `src/context/`, and `src/utils/` hold reusable client logic.

## Data and engineering evidence

Values must retain provenance and status: measured, calculated, estimated, simulated, or unknown. Assumptions must be explicit. The system must not describe a design as safe without suitable engineering validation. Generated CAD requires user approval before execution.

## Initial deployment shape

During the foundation phase, the frontend and backend run as separate local development servers. The frontend health integration must use configuration rather than hard-coded deployment assumptions. Persistence, authentication, and production deployment are outside the initial scaffold.
