export function matchesMeshIdentity(data, identity) {
  return Boolean(
    data &&
      identity?.reconstructionId &&
      data.reconstruction_id === identity.reconstructionId &&
      data.msh_sha256 === identity.mshSha256 &&
      data.source_stl_sha256 === identity.sourceStlSha256,
  )
}

export function validateMeshNodeIds(nodeIds) {
  if (!Array.isArray(nodeIds) || nodeIds.length < 4) {
    return 'Mesh preview must contain at least four node IDs.'
  }
  if (nodeIds.some((id) => !Number.isSafeInteger(id) || id <= 0)) {
    return 'Mesh preview contains invalid original Gmsh node IDs.'
  }
  if (new Set(nodeIds).size !== nodeIds.length) {
    return 'Mesh preview contains duplicate original Gmsh node IDs.'
  }
  return ''
}

export function validateRegionIds(loadIds, supportIds, preview) {
  if (!Array.isArray(loadIds) || !Array.isArray(supportIds)) {
    return 'Saved region data must contain node ID arrays.'
  }
  const nodeIdError = validateMeshNodeIds(preview?.node_ids)
  if (nodeIdError) return nodeIdError
  if (!loadIds.length || !supportIds.length) {
    return 'Select at least one node for both the load and support regions.'
  }
  const validIds = new Set(preview.node_ids)
  const validList = (ids) =>
    ids.every((id) => Number.isSafeInteger(id) && id > 0 && validIds.has(id))
  if (!validList(loadIds) || !validList(supportIds)) {
    return 'Region selection contains node IDs that are not present in the current mesh.'
  }
  if (new Set(loadIds).size !== loadIds.length || new Set(supportIds).size !== supportIds.length) {
    return 'Region selection contains duplicate node IDs.'
  }
  const supportSet = new Set(supportIds)
  if (loadIds.some((id) => supportSet.has(id))) {
    return 'Load and support regions must not contain the same node IDs.'
  }
  return ''
}

export function matchesSavedSelection(selection, identity, loadIds, supportIds) {
  const sameIds = (actual, expected) =>
    Array.isArray(actual) &&
    actual.length === expected.length &&
    actual.every((id, index) => id === expected[index])

  return (
    matchesMeshIdentity(selection, identity) &&
    sameIds(selection.load_node_ids, loadIds) &&
    sameIds(selection.support_node_ids, supportIds)
  )
}

export function meshRequestIsCurrent(requestId, activeRequestId, requestIdentity, activeIdentity) {
  return requestId === activeRequestId && requestIdentity === activeIdentity
}
