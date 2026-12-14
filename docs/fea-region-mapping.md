# Explicit FEA mesh region mapping

The region-selection API accepts original Gmsh node IDs, not dense NumPy array indices.

- `PUT /api/fea/regions/{reconstruction_id}` persists non-empty load and support node sets.
- The request must include the exact MSH2 SHA-256 and source CAD STL SHA-256.
- Node IDs are checked against the versioned node identity manifest whose digest is recorded in the validated mesh report.
- Load and support sets must be disjoint. Unknown, duplicate, non-positive, stale, or unverified IDs are rejected.
- `GET /api/fea/regions/{reconstruction_id}` returns a selection only while its mesh and source STL identities remain current.

This is a backend persistence/validation foundation. It does not provide a graphical mesh picker and does not enable CalculiX execution. Solver execution remains blocked pending independent review of the region semantics and UI selection workflow.
