# Versioned FEA mesh regions and physical boundary mapping

## Mesh-node regions

The region-selection API accepts original Gmsh node IDs, not dense NumPy array indices.

- `PUT /api/fea/regions/{reconstruction_id}` persists non-empty load and support node sets. The request includes the expected region revision, MSH2 SHA-256, and source CAD STL SHA-256.
- SQLite transactions and revision checks reject stale writes with HTTP 409. Each committed revision preserves the prior and new selection in audit history.
- Node IDs are checked against the hash-verified node identity manifest for the current validated mesh. Unknown, duplicate, non-positive, stale, unverified, or overlapping IDs are rejected.
- `GET /api/fea/regions/{reconstruction_id}` includes `mesh_identity_current`; the UI restores saved IDs only when the reconstruction, mesh, STL, and node manifest still match.
- `GET /api/fea/regions/{reconstruction_id}/history` returns revision snapshots and timestamps.

## Physical boundary mapping

Mesh node selection does not establish a physical load or mounting interface. The separate boundary-mapping record describes the physical load application and support interfaces, load type, direction, magnitude, units, and support semantics. It is bound to the exact region revision and both mesh/source hashes.

- `PUT /api/fea/boundary-mapping/{reconstruction_id}` saves a mapping with an explicit accuracy confirmation and marks it `PENDING_REVIEW`. Expected region and mapping revisions are required.
- `POST /api/fea/boundary-mapping/{reconstruction_id}/approve` requires explicit review confirmation and a review note. A changed region or stale hash prevents approval.
- `GET /api/fea/boundary-mapping/{reconstruction_id}` and `/history` expose the current mapping and append-only saved/approval events.

REVIVO has no authenticated reviewer identity. Approval is therefore self-attested and is not an authenticated independent engineering sign-off.

## Solver safety

CalculiX execution remains blocked even when a mesh-node selection and mapping have been saved or approved. The current input-deck generator does not consume those mapped regions and semantics; neither solver availability nor UI confirmation enables execution. Do not interpret selected nodes, mapping approval, or mesh validation as evidence of physically correct boundary conditions or structural safety.
