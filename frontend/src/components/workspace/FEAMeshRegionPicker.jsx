import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { BufferGeometry, Float32BufferAttribute } from 'three'
import { getFEAMeshPreview, getFEARegionSelection, saveFEARegionSelection } from '../../services/api'
import StatusBadge from '../common/StatusBadge'

function buildGeometry(preview) {
  const source = preview.coordinates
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
  return { normalized, surfaceGeometry, lineGeometry, pointGeometry, boundaryFaces, boundaryFaceCount: boundaryFaces.length }
}

function validateRegionIds(loadIds, supportIds, preview) {
  if (!Array.isArray(loadIds) || !Array.isArray(supportIds)) return 'Saved region data must contain node ID arrays.'
  const validIds = new Set(preview.node_ids)
  const validList = (ids) => ids.every((id) => Number.isSafeInteger(id) && id > 0 && validIds.has(id))
  if (!validList(loadIds) || !validList(supportIds)) return 'Region selection contains node IDs that are not present in the current mesh.'
  if (new Set(loadIds).size !== loadIds.length || new Set(supportIds).size !== supportIds.length) return 'Region selection contains duplicate node IDs.'
  if (loadIds.some((id) => supportIds.includes(id))) return 'Load and support regions must not contain the same node IDs.'
  return ''
}

function MeshScene({ preview, selectedLoad, selectedSupport, onNodeClick }) {
  const geometry = useMemo(() => buildGeometry(preview), [preview])
  const loadPositions = useMemo(() => [...selectedLoad].map((id) => geometry.normalized[preview.node_ids.indexOf(id)]).filter(Boolean).flat(), [geometry, preview.node_ids, selectedLoad])
  const supportPositions = useMemo(() => [...selectedSupport].map((id) => geometry.normalized[preview.node_ids.indexOf(id)]).filter(Boolean).flat(), [geometry, preview.node_ids, selectedSupport])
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

export default function FEAMeshRegionPicker({ reconstructionId, readiness, onNotice }) {
  const [preview, setPreview] = useState(null)
  const [mode, setMode] = useState('load')
  const [loadIds, setLoadIds] = useState([])
  const [supportIds, setSupportIds] = useState([])
  const [saved, setSaved] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const previewRequestRef = useRef(0)

  const loadPreview = useCallback(async () => {
    if (!reconstructionId) return
    const requestId = ++previewRequestRef.current
    const isCurrentRequest = () => previewRequestRef.current === requestId
    setBusy(true)
    setError('')
    try {
      const data = await getFEAMeshPreview(reconstructionId)
      if (!isCurrentRequest()) return
      if (data.msh_sha256 !== readiness?.msh_sha256 || data.source_stl_sha256 !== readiness?.source_stl_sha256) {
        throw new Error('Mesh preview identity differs from the current readiness report. Refresh readiness and mesh.')
      }
      setPreview(data)
      try {
        const existing = await getFEARegionSelection(reconstructionId)
        if (!isCurrentRequest()) return
        if (existing.msh_sha256 === data.msh_sha256 && existing.source_stl_sha256 === data.source_stl_sha256) {
          const validationError = validateRegionIds(existing.load_node_ids, existing.support_node_ids, data)
          if (validationError) {
            setLoadIds([])
            setSupportIds([])
            setSaved(null)
            setError(validationError + ' Existing saved regions were not loaded.')
          } else {
            setLoadIds(existing.load_node_ids)
            setSupportIds(existing.support_node_ids)
            setSaved(existing)
          }
        } else {
          setLoadIds([])
          setSupportIds([])
          setSaved(null)
        }
      } catch {
        if (!isCurrentRequest()) return
        setLoadIds([])
        setSupportIds([])
        setSaved(null)
      }
    } catch (err) {
      if (!isCurrentRequest()) return
      setError(err.message || 'Unable to load validated mesh.')
      setPreview(null)
    } finally {
      if (isCurrentRequest()) setBusy(false)
    }
  }, [reconstructionId, readiness?.msh_sha256, readiness?.source_stl_sha256])

  useEffect(() => {
    previewRequestRef.current += 1
    setPreview(null)
    setLoadIds([])
    setSupportIds([])
    setSaved(null)
    loadPreview()
    return () => { previewRequestRef.current += 1 }
  }, [loadPreview])

  function selectNode(id) {
    if (!Number.isSafeInteger(id) || id <= 0) return
    if (mode === 'load') {
      setLoadIds((current) => current.includes(id) ? current.filter((v) => v !== id) : [...current, id])
      setSupportIds((current) => current.filter((v) => v !== id))
    } else {
      setSupportIds((current) => current.includes(id) ? current.filter((v) => v !== id) : [...current, id])
      setLoadIds((current) => current.filter((v) => v !== id))
    }
    setSaved(null)
  }

  async function saveSelection() {
    if (!preview || !loadIds.length || !supportIds.length) {
      setError('Select at least one load node and one support node.')
      return
    }
    const validationError = validateRegionIds(loadIds, supportIds, preview)
    if (validationError) {
      setError(validationError)
      return
    }
    setBusy(true)
    setError('')
    try {
      const result = await saveFEARegionSelection(reconstructionId, {
        msh_sha256: preview.msh_sha256,
        source_stl_sha256: preview.source_stl_sha256,
        load_node_ids: loadIds,
        support_node_ids: supportIds,
      })
      setSaved(result)
      onNotice?.('Mesh node regions saved against the current validated mesh. Solver remains blocked for engineering review.')
    } catch (err) {
      setError(err.message || 'Unable to save mesh node regions.')
    } finally {
      setBusy(false)
    }
  }

  const canLoad = readiness?.tetrahedral_mesh_validation_status === 'VALIDATED' && Boolean(readiness?.msh_sha256 && readiness?.source_stl_sha256)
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
          {preview && (
            <>
              <div className="ws-fea-mesh-canvas" aria-label="Interactive tetrahedral mesh node selector">
                <Canvas camera={{ position: [3.5, 2.8, 4], fov: 45 }} dpr={[1, 1.5]}>
                  <color attach="background" args={['#071116']} />
                  <MeshScene preview={preview} selectedLoad={new Set(loadIds)} selectedSupport={new Set(supportIds)} onNodeClick={selectNode} />
                </Canvas>
              </div>
              <p className="ws-muted-note">Nodes: {preview.node_ids.length.toLocaleString()} · Tetrahedra: {preview.tetrahedra.length.toLocaleString()} · Units: {preview.model_units} · Active tool: {mode === 'load' ? 'Load nodes' : 'Support nodes'}</p>
              <div className="ws-fea-selection-review" aria-live="polite">
                <strong>Selection review</strong>
                <p className="ws-muted-note">Load region: {loadIds.length} node(s) · Support region: {supportIds.length} node(s) · Overlap: none</p>
                <div className="ws-export-row">
                  <span className="ws-muted-note">Load IDs: {loadIds.length ? loadIds.slice().sort((a, b) => a - b).join(', ') : 'None selected'}</span>
                  <button type="button" className="ws-subtle-button" onClick={() => { setLoadIds([]); setSaved(null) }} disabled={busy || !loadIds.length}>Clear load</button>
                </div>
                <div className="ws-export-row">
                  <span className="ws-muted-note">Support IDs: {supportIds.length ? supportIds.slice().sort((a, b) => a - b).join(', ') : 'None selected'}</span>
                  <button type="button" className="ws-subtle-button" onClick={() => { setSupportIds([]); setSaved(null) }} disabled={busy || !supportIds.length}>Clear support</button>
                </div>
                <p className="ws-muted-note">Review these node IDs against the real mounting and loading interfaces before saving. Node counts do not establish physically correct boundary conditions.</p>
              </div>
              <div className="ws-export-row">
                <button type="button" className="ws-primary-button" onClick={saveSelection} disabled={busy || !loadIds.length || !supportIds.length}>Save Mesh Regions</button>
                <button type="button" className="ws-subtle-button" onClick={() => { setLoadIds([]); setSupportIds([]); setSaved(null) }} disabled={busy}>Clear Selection</button>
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
