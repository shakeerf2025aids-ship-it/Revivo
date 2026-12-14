import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { BufferGeometry, Float32BufferAttribute } from 'three'
import { getFEAMeshPreview, getFEARegionSelection, saveFEARegionSelection } from '../../services/api'
import {
  matchesMeshIdentity,
  matchesSavedSelection,
  meshRequestIsCurrent,
  validateMeshNodeIds,
  validateRegionIds,
} from '../../utils/feaMeshSelection'
import StatusBadge from '../common/StatusBadge'

function buildGeometry(preview) {
  const source = preview.coordinates
  const nodeIdError = validateMeshNodeIds(preview.node_ids)
  if (nodeIdError) throw new Error(nodeIdError)
  if (!Array.isArray(source) || source.length !== preview.node_ids.length || source.length < 4) {
    throw new Error('Mesh preview has inconsistent node coordinates and IDs.')
  }
  const points = source.map((p) => p.map(Number))
  if (points.some((p) => p.length !== 3 || p.some((v) => !Number.isFinite(v)))) {
    throw new Error('Mesh preview contains invalid coordinates.')
  }
  const min = [0, 1, 2].map((axis) => Math.min(...points.map((p) => p[axis])))
  const max = [0, 1, 2].map((axis) => Math.max(...points.map((p) => p[axis])))
  const center = min.map((v, axis) => (v + max[axis]) / 2)
  const span = Math.max(...min.map((v, axis) => max[axis] - v), 1e-9)
  const normalized = points.map((p) => p.map((v, axis) => ((v - center[axis]) / span) * 3))
  const idToIndex = new Map(preview.node_ids.map((id, index) => [id, index]))
  const faceCounts = new Map()
  const faceIndices = new Map()
  const faces = [[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]]
  for (const tet of preview.tetrahedra) {
    if (!Array.isArray(tet) || tet.length !== 4 || tet.some((id) => !idToIndex.has(id))) throw new Error('Mesh preview contains invalid tetrahedral connectivity.')
    const idx = tet.map((id) => idToIndex.get(id))
    for (const face of faces) {
      const tri = face.map((corner) => idx[corner])
      const key = [...tri].sort((a, b) => a - b).join(':')
      faceCounts.set(key, (faceCounts.get(key) || 0) + 1)
      if (!faceIndices.has(key)) faceIndices.set(key, tri)
    }
  }
  // Faces shared by two tetrahedra are internal. Render only exterior faces.
  const boundaryFaces = [...faceCounts.entries()].filter(([, count]) => count === 1).map(([key]) => faceIndices.get(key))
  const surfacePositions = []
  const surfaceEdges = new Set()
  for (const tri of boundaryFaces) {
    surfacePositions.push(...tri.flatMap((index) => normalized[index]))
    for (const pair of [[tri[0], tri[1]], [tri[1], tri[2]], [tri[2], tri[0]]]) {
      const [a, b] = pair
      surfaceEdges.add(a < b ? a + ':' + b : b + ':' + a)
    }
  }
  const edgePositions = []
  for (const key of surfaceEdges) { const [a, b] = key.split(':').map(Number); edgePositions.push(...normalized[a], ...normalized[b]) }
  const surfaceGeometry = new BufferGeometry()
  surfaceGeometry.setAttribute('position', new Float32BufferAttribute(surfacePositions, 3))
  surfaceGeometry.computeVertexNormals()
  const lineGeometry = new BufferGeometry()
  lineGeometry.setAttribute('position', new Float32BufferAttribute(edgePositions, 3))
  const pointGeometry = new BufferGeometry()
  pointGeometry.setAttribute('position', new Float32BufferAttribute(normalized.flat(), 3))
  return { normalized, idToIndex, surfaceGeometry, lineGeometry, pointGeometry, boundaryFaces, boundaryFaceCount: boundaryFaces.length }
}

function MeshScene({ preview, selectedLoad, selectedSupport, onNodeClick }) {
  const geometry = useMemo(() => buildGeometry(preview), [preview])
  const loadPositions = useMemo(() => [...selectedLoad].flatMap((id) => {
    const index = geometry.idToIndex.get(id)
    return index === undefined ? [] : geometry.normalized[index]
  }), [geometry, selectedLoad])
  const supportPositions = useMemo(() => [...selectedSupport].flatMap((id) => {
    const index = geometry.idToIndex.get(id)
    return index === undefined ? [] : geometry.normalized[index]
  }), [geometry, selectedSupport])
  const loadGeometry = useMemo(() => {
    const g = new BufferGeometry()
    g.setAttribute('position', new Float32BufferAttribute(loadPositions, 3))
    return g
  }, [loadPositions])
  const supportGeometry = useMemo(() => {
    const g = new BufferGeometry()
    g.setAttribute('position', new Float32BufferAttribute(supportPositions, 3))
    return g
  }, [supportPositions])

  // Keep the stable mesh geometry alive when only selection overlays change.
  useEffect(() => () => {
    geometry.surfaceGeometry.dispose()
    geometry.lineGeometry.dispose()
    geometry.pointGeometry.dispose()
  }, [geometry])

  useEffect(() => () => {
    loadGeometry.dispose()
    supportGeometry.dispose()
  }, [loadGeometry, supportGeometry])

  return (
    <>
      <ambientLight intensity={1.1} />
      <directionalLight position={[4, 5, 6]} intensity={1.4} />
      <mesh geometry={geometry.surfaceGeometry} onClick={(event) => {
        event.stopPropagation()
        const face = geometry.boundaryFaces[event.faceIndex]
        if (!face) return
        const nearest = face.map((index) => {
          const point = geometry.normalized[index]
          const dx = event.point.x - point[0]
          const dy = event.point.y - point[1]
          const dz = event.point.z - point[2]
          return { index, distance: dx * dx + dy * dy + dz * dz }
        }).sort((a, b) => a.distance - b.distance)[0]
        if (nearest) onNodeClick(preview.node_ids[nearest.index])
      }}>
        <meshStandardMaterial color="#58717d" roughness={0.82} metalness={0.12} side={2} />
      </mesh>
      <lineSegments geometry={geometry.lineGeometry}>
        <lineBasicMaterial color="#8da5b1" transparent opacity={0.8} />
      </lineSegments>
      <points geometry={geometry.pointGeometry} onClick={(event) => {
        event.stopPropagation()
        if (Number.isInteger(event.index)) onNodeClick(preview.node_ids[event.index])
      }}>
        <pointsMaterial color="#d7e4e8" size={0.055} sizeAttenuation depthWrite={false} />
      </points>
      <points geometry={loadGeometry}>
        <pointsMaterial color="#ff9d43" size={0.13} sizeAttenuation depthWrite={false} />
      </points>
      <points geometry={supportGeometry}>
        <pointsMaterial color="#36d6a0" size={0.13} sizeAttenuation depthWrite={false} />
      </points>
      <OrbitControls makeDefault enableDamping />
    </>
  )
}

export default function FEAMeshRegionPicker({ reconstructionId, readiness, onNotice, onSelectionChange }) {
  const [preview, setPreview] = useState(null)
  const [mode, setMode] = useState('load')
  const [loadIds, setLoadIds] = useState([])
  const [supportIds, setSupportIds] = useState([])
  const [saved, setSaved] = useState(null)
  const [regionRevision, setRegionRevision] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const previewRequestRef = useRef(0)
  const saveRequestRef = useRef(0)
  const selectionRevisionRef = useRef(0)
  const identity = {
    reconstructionId,
    mshSha256: readiness?.msh_sha256,
    sourceStlSha256: readiness?.source_stl_sha256,
  }
  const identityKey = JSON.stringify([
    identity.reconstructionId || '',
    identity.mshSha256 || '',
    identity.sourceStlSha256 || '',
    readiness?.tetrahedral_mesh_validation_status || '',
  ])
  const currentIdentityKeyRef = useRef(identityKey)
  currentIdentityKeyRef.current = identityKey
  const canLoad = readiness?.tetrahedral_mesh_validation_status === 'VALIDATED' &&
    Boolean(identity.mshSha256 && identity.sourceStlSha256 && reconstructionId)

  const loadPreview = useCallback(async () => {
    if (!canLoad) return
    const requestId = ++previewRequestRef.current
    const requestedIdentityKey = identityKey
    const requestedIdentity = {
      reconstructionId,
      mshSha256: readiness?.msh_sha256,
      sourceStlSha256: readiness?.source_stl_sha256,
    }
    const isCurrentRequest = () =>
      meshRequestIsCurrent(
        requestId,
        previewRequestRef.current,
        requestedIdentityKey,
        currentIdentityKeyRef.current,
      )
    setBusy(true)
    setError('')
    try {
      const data = await getFEAMeshPreview(reconstructionId)
      if (!isCurrentRequest()) return
      if (!matchesMeshIdentity(data, requestedIdentity)) {
        throw new Error('Mesh preview identity differs from the current readiness report. Refresh readiness and mesh.')
      }
      setPreview(data)
      try {
        const existing = await getFEARegionSelection(reconstructionId)
        if (!isCurrentRequest()) return
        if (matchesMeshIdentity(existing, requestedIdentity)) {
          const validationError = validateRegionIds(existing.load_node_ids, existing.support_node_ids, data)
          if (!existing.mesh_identity_current || validationError) {
            setRegionRevision(existing.region_revision)
            setLoadIds([])
            setSupportIds([])
            setSaved(null)
            onSelectionChange?.(null)
            setError(
              !existing.mesh_identity_current
                ? 'Saved regions refer to a stale mesh identity and were not loaded.'
                : validationError + ' Existing saved regions were not loaded.',
            )
          } else {
            setRegionRevision(existing.region_revision)
            setLoadIds(existing.load_node_ids)
            setSupportIds(existing.support_node_ids)
            setSaved(existing)
            onSelectionChange?.(existing)
          }
        } else {
          setRegionRevision(existing.region_revision)
          setLoadIds([])
          setSupportIds([])
          setSaved(null)
          onSelectionChange?.(null)
          setError('Saved regions belong to a different reconstruction or mesh and were not loaded.')
        }
      } catch (err) {
        if (!isCurrentRequest()) return
        setRegionRevision(err.status === 404 ? 0 : null)
        setLoadIds([])
        setSupportIds([])
        setSaved(null)
        onSelectionChange?.(null)
        if (err.status !== 404) {
          setError(`Unable to verify saved regions; none were loaded. ${err.message || ''}`.trim())
        }
      }
    } catch (err) {
      if (!isCurrentRequest()) return
      setError(err.message || 'Unable to load validated mesh.')
      setPreview(null)
      setLoadIds([])
      setSupportIds([])
      setSaved(null)
      setRegionRevision(null)
      onSelectionChange?.(null)
    } finally {
      if (isCurrentRequest()) setBusy(false)
    }
  }, [canLoad, identityKey, onSelectionChange, reconstructionId, readiness?.msh_sha256, readiness?.source_stl_sha256])

  useEffect(() => {
    previewRequestRef.current += 1
    saveRequestRef.current += 1
    selectionRevisionRef.current += 1
    setPreview(null)
    setLoadIds([])
    setSupportIds([])
    setSaved(null)
    setRegionRevision(null)
    setError('')
    onSelectionChange?.(null)
    setBusy(false)
    if (canLoad) loadPreview()
    return () => {
      previewRequestRef.current += 1
      saveRequestRef.current += 1
    }
  }, [canLoad, identityKey, loadPreview, onSelectionChange])

  function selectNode(id) {
    if (busy || !canLoad || !Number.isSafeInteger(id) || id <= 0 || !availableNodeIds.has(id)) return
    selectionRevisionRef.current += 1
    if (mode === 'load') {
      setLoadIds((current) => current.includes(id) ? current.filter((v) => v !== id) : [...current, id])
      setSupportIds((current) => current.filter((v) => v !== id))
    } else {
      setSupportIds((current) => current.includes(id) ? current.filter((v) => v !== id) : [...current, id])
      setLoadIds((current) => current.filter((v) => v !== id))
    }
    setSaved(null)
    onSelectionChange?.(null)
  }

  async function saveSelection() {
    if (regionRevision === null) {
      setError('Reload the current region revision before saving changes.')
      return
    }
    if (!preview || !loadIds.length || !supportIds.length || !matchesMeshIdentity(preview, identity)) {
      setError('Select at least one load node and one support node.')
      return
    }
    const validationError = validateRegionIds(loadIds, supportIds, preview)
    if (validationError) {
      setError(validationError)
      return
    }
    const loadSnapshot = [...loadIds]
    const supportSnapshot = [...supportIds]
    const requestedIdentityKey = identityKey
    const selectionRevision = selectionRevisionRef.current
    const requestId = ++saveRequestRef.current
    const isCurrentRequest = () =>
      meshRequestIsCurrent(
        requestId,
        saveRequestRef.current,
        requestedIdentityKey,
        currentIdentityKeyRef.current,
      )
    setBusy(true)
    setError('')
    try {
      const result = await saveFEARegionSelection(reconstructionId, {
        expected_revision: regionRevision,
        msh_sha256: identity.mshSha256,
        source_stl_sha256: identity.sourceStlSha256,
        load_node_ids: loadSnapshot,
        support_node_ids: supportSnapshot,
      })
      if (!isCurrentRequest()) return
      if (selectionRevisionRef.current !== selectionRevision) {
        setSaved(null)
        setError('Selection changed while saving. Review the current node IDs and save again.')
        return
      }
      if (
        !matchesSavedSelection(result, identity, loadSnapshot, supportSnapshot) ||
        result.region_revision !== regionRevision + 1
      ) {
        throw new Error('Save response does not match the current reconstruction, mesh, or selected node IDs.')
      }
      setRegionRevision(result.region_revision)
      setSaved(result)
      onSelectionChange?.(result)
      onNotice?.('Mesh node regions saved against the current validated mesh. Solver remains blocked for engineering review.')
    } catch (err) {
      if (isCurrentRequest()) setError(err.message || 'Unable to save mesh node regions.')
    } finally {
      if (isCurrentRequest()) setBusy(false)
    }
  }

  const previewIsCurrent = matchesMeshIdentity(preview, identity) && canLoad
  const visibleLoadIds = loadIds.slice(0, 100)
  const visibleSupportIds = supportIds.slice(0, 100)
  const availableNodeIds = useMemo(() => new Set(preview?.node_ids || []), [preview])
  const selectedLoad = useMemo(() => new Set(loadIds), [loadIds])
  const selectedSupport = useMemo(() => new Set(supportIds), [supportIds])

  function clearRegion(region) {
    if (busy) return
    selectionRevisionRef.current += 1
    if (region === 'load' || region === 'all') setLoadIds([])
    if (region === 'support' || region === 'all') setSupportIds([])
    setSaved(null)
    onSelectionChange?.(null)
  }
  return (
    <div className="ws-subblock ws-fea-region-editor">
      <div className="ws-subblock-head">
        <strong>3D Mesh Region Selection</strong>
        <StatusBadge tone={saved ? 'saved' : 'pending'}>{saved ? 'SAVED' : 'UNSAVED'}</StatusBadge>
      </div>
      <p className="ws-muted-note">Click mesh nodes to assign them to the active region. Orange = load, green = support. Rotate and zoom to inspect the mesh. Node selection identifies mesh node points only, not physical faces or verified load distributions.</p>
      {!canLoad && <p className="ws-validation-error">A currently validated tetrahedral mesh and matching source STL identity are required.</p>}
      {canLoad && (
        <>
          <div className="ws-export-row">
            <button type="button" className={mode === 'load' ? 'ws-primary-button' : 'ws-subtle-button'} onClick={() => setMode('load')}>Select Load Nodes ({loadIds.length})</button>
            <button type="button" className={mode === 'support' ? 'ws-primary-button' : 'ws-subtle-button'} onClick={() => setMode('support')}>Select Support Nodes ({supportIds.length})</button>
            <button type="button" className="ws-subtle-button" onClick={loadPreview} disabled={busy}>Reload Mesh</button>
          </div>
          {busy && <p className="ws-muted-note">Loading or saving mesh data…</p>}
          {previewIsCurrent && preview && (
            <>
              <div className="ws-fea-mesh-canvas" aria-label="Interactive tetrahedral mesh node selector">
                <Canvas camera={{ position: [3.5, 2.8, 4], fov: 45 }} dpr={[1, 1.5]}>
                  <color attach="background" args={['#071116']} />
                  <MeshScene preview={preview} selectedLoad={selectedLoad} selectedSupport={selectedSupport} onNodeClick={selectNode} />
                </Canvas>
              </div>
              <p className="ws-muted-note">Nodes: {preview.node_ids.length.toLocaleString()} · Tetrahedra: {preview.tetrahedra.length.toLocaleString()} · Units: {preview.model_units} · Active tool: {mode === 'load' ? 'Load nodes' : 'Support nodes'}</p>
              <div className="ws-fea-selection-review" aria-live="polite">
                <strong>Selection review</strong>
                <p className="ws-muted-note">Load region: {loadIds.length} node(s) · Support region: {supportIds.length} node(s) · Overlap: none</p>
                <div className="ws-export-row">
                  <span className="ws-muted-note">Load IDs: {loadIds.length ? `${visibleLoadIds.slice().sort((a, b) => a - b).join(', ')}${loadIds.length > visibleLoadIds.length ? `, … ${loadIds.length - visibleLoadIds.length} more` : ''}` : 'None selected'}</span>
                  <button type="button" className="ws-subtle-button" onClick={() => clearRegion('load')} disabled={busy || !loadIds.length}>Clear load</button>
                </div>
                <div className="ws-export-row">
                  <span className="ws-muted-note">Support IDs: {supportIds.length ? `${visibleSupportIds.slice().sort((a, b) => a - b).join(', ')}${supportIds.length > visibleSupportIds.length ? `, … ${supportIds.length - visibleSupportIds.length} more` : ''}` : 'None selected'}</span>
                  <button type="button" className="ws-subtle-button" onClick={() => clearRegion('support')} disabled={busy || !supportIds.length}>Clear support</button>
                </div>
                <p className="ws-muted-note">Review these node IDs against the real mounting and loading interfaces before saving. Node counts do not establish physically correct boundary conditions.</p>
              </div>
              <div className="ws-export-row">
                <button type="button" className="ws-primary-button" onClick={saveSelection} disabled={busy || regionRevision === null || !loadIds.length || !supportIds.length}>Save Mesh Regions</button>
                <button type="button" className="ws-subtle-button" onClick={() => clearRegion('all')} disabled={busy}>Clear Selection</button>
              </div>
              {saved && <p className="ws-muted-note" role="status">Saved {saved.load_node_ids.length} load node(s) and {saved.support_node_ids.length} support node(s). Solver remains blocked pending engineering review.</p>}
            </>
          )}
        </>
      )}
      {error && <p className="ws-validation-error" role="alert">{error}</p>}
    </div>
  )
}
