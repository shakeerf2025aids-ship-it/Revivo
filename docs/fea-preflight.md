# REVIVO FEA preflight foundation

## Current scope

The initial FEA phase adds a capability probe and a validated input preflight API. It does **not** execute a finite-element solver and does not produce stress, displacement, strain, factor-of-safety, or manufacturing-readiness results.

## Endpoints

- `GET /api/fea/capabilities`: probes configured FreeCAD and CalculiX executables.
- `POST /api/fea/preflight`: validates user-supplied material properties, load vector, and descriptive support/load assumptions.

## Configuration

Set `FREECAD_EXECUTABLE` and `CALCULIX_EXECUTABLE` in the backend environment when the tools are installed. The defaults are `FreeCADCmd` and `ccx`.

## Input requirements

The caller must supply material name, elastic modulus in MPa, Poisson ratio, yield strength in MPa, and a non-zero force vector in N. Density is optional. Load and support descriptions are required, but descriptive text is not automatically converted into mesh boundary conditions.

## Explicit limitations

Preflight returns `NOT_RUN`. A verified tetrahedral mesh, mesh-quality checks, mapped node/element sets, solver deck generation, solver execution, convergence checks, and result validation are still required before any structural result can be reported. User-entered material properties and boundary conditions are not independently verified.
