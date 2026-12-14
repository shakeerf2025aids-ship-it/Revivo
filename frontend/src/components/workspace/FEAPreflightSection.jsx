import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Box,
  CheckCircle2,
  LoaderCircle,
  RefreshCw,
} from 'lucide-react'
import {
  auditFEASurfaceMesh,
  generateFEATetrahedralMesh,
  getFEACapabilities,
  getFEAReadiness,
  getFEARegionSelection,
  saveFEARegionSelection,
  getFEAVolumeMeshCapabilities,
  runFEAPreflight,
} from '../../services/api'
import {
  deriveFeaReadinessUiState,
  getFeaStatusTone,
} from '../../utils/reconstructionHelpers'
import StatusBadge from '../common/StatusBadge'

const EMPTY = {
  material_name: '',
  elastic_modulus_mpa: '',
  poisson_ratio: '',
  yield_strength_mpa: '',
  density_kg_m3: '',
  force_x_n: '0',
  force_y_n: '0',
  force_z_n: '',
  load_description: '',
  support_description: '',
  confirm_material_properties: false,
  confirm_loads: false,
  confirm_supports: false,
}

function Field({ label, name, value, onChange, type = 'number', placeholder = '' }) {
  return (
    <label className="ws-fea-field">
      <span>{label}</span>
      <input
        name={name}
        onChange={(event) => onChange(name, event.target.value)}
        placeholder={placeholder}
        required={name !== 'density_kg_m3'}
        step={type === 'number' ? 'any' : undefined}
        type={type}
        value={value}
      />
    </label>
  )
}

export default function FEAPreflightSection({ reconstruction = null, onNotice }) {
  const [values, setValues] = useState(EMPTY)
  const [capabilities, setCapabilities] = useState(null)
  const [mesherCaps, setMesherCaps] = useState(null)
  const [readiness, setReadiness] = useState(null)
  const [surfaceAudit, setSurfaceAudit] = useState(null)
  const [tetMeshResult, setTetMeshResult] = useState(null)
  const [result, setResult] = useState(null)
  const [solveResult, setSolveResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [meshing, setMeshing] = useState(false)
  const [solving, setSolving] = useState(false)
  const [probing, setProbing] = useState(true)
  const [loadNodeText, setLoadNodeText] = useState('')
  const [supportNodeText, setSupportNodeText] = useState('')
  const [regionSelection, setRegionSelection] = useState(null)
  const [regionBusy, setRegionBusy] = useState(false)

  const refreshReadiness = useCallback(async (recId) => {
    if (!recId) {
      setReadiness(null)
      return
    }
    try {
      const report = await getFEAReadiness(recId)
      setReadiness(report)
    } catch {
      // Leave previous readiness empty cleanly if job isn't persisted yet.
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    Promise.allSettled([getFEACapabilities(), getFEAVolumeMeshCapabilities()])
      .then(([solverRes, mesherRes]) => {
        if (cancelled) return
        if (solverRes.status === 'fulfilled') setCapabilities(solverRes.value)
        else setError(solverRes.reason?.message || 'Unable to check solver availability.')
        if (mesherRes.status === 'fulfilled') setMesherCaps(mesherRes.value)
      })
      .finally(() => {
        if (!cancelled) setProbing(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    setSurfaceAudit(null)
    setTetMeshResult(null)
    setSolveResult(null)
    setRegionSelection(null)
    setLoadNodeText('')
    setSupportNodeText('')
    if (reconstruction?.reconstruction_id && reconstruction?.status === 'completed') {
      refreshReadiness(reconstruction.reconstruction_id)
      getFEARegionSelection(reconstruction.reconstruction_id).then((saved) => {
        setRegionSelection(saved)
        setLoadNodeText(saved.load_node_ids.join(', '))
        setSupportNodeText(saved.support_node_ids.join(', '))
      }).catch(() => setRegionSelection(null))
    } else {
      setReadiness(null)
    }
  }, [
    reconstruction?.reconstruction_id,
    reconstruction?.status,
    reconstruction?.cad_report?.geometry_validation_status,
    reconstruction?.scale_calibration_status,
    refreshReadiness,
  ])

  function update(name, value) {
    setValues((current) => ({ ...current, [name]: value }))
    setResult(null)
    setSolveResult(null)
  }

  function buildPayload() {
    const payload = {
      material_name: values.material_name.trim(),
      elastic_modulus_mpa: Number(values.elastic_modulus_mpa),
      poisson_ratio: Number(values.poisson_ratio),
      yield_strength_mpa: Number(values.yield_strength_mpa),
      force_x_n: Number(values.force_x_n || 0),
      force_y_n: Number(values.force_y_n || 0),
      force_z_n: Number(values.force_z_n || 0),
      load_description: values.load_description.trim(),
      support_description: values.support_description.trim(),
      analysis_type: 'linear_static',
      confirm_material_properties: Boolean(values.confirm_material_properties),
      confirm_loads: Boolean(values.confirm_loads),
      confirm_supports: Boolean(values.confirm_supports),
    }
    if (String(values.density_kg_m3).trim()) {
      payload.density_kg_m3 = Number(values.density_kg_m3)
    }
    return payload
  }

  async function handleAuditSurface() {
    if (!reconstruction?.reconstruction_id) return
    setError('')
    setMeshing(true)
    try {
      const audit = await auditFEASurfaceMesh(reconstruction.reconstruction_id)
      setSurfaceAudit(audit)
      await refreshReadiness(reconstruction.reconstruction_id)
      onNotice?.(`CAD surface audit status: ${audit.status}.`)
    } catch (err) {
      setError(err.message || 'CAD surface mesh audit failed.')
    } finally {
      setMeshing(false)
    }
  }

  async function handleGenerateTetrahedralMesh() {
    if (!reconstruction?.reconstruction_id) return
    setError('')
    setMeshing(true)
    try {
      const meshRes = await generateFEATetrahedralMesh(reconstruction.reconstruction_id)
      setTetMeshResult(meshRes)
      await refreshReadiness(reconstruction.reconstruction_id)
      onNotice?.(`Tetrahedral mesh status: ${meshRes.status}.`)
    } catch (err) {
      setError(err.message || 'Tetrahedral volume mesh generation failed.')
    } finally {
      setMeshing(false)
    }
  }


  function parseNodeIds(raw) {
    const tokens = raw.split(/[\\s,;]+/).filter(Boolean)
    if (!tokens.length || tokens.some((token) => !/^\\d+$/.test(token))) {
      throw new Error('Enter one or more positive original Gmsh node IDs, separated by commas or spaces.')
    }
    const ids = tokens.map(Number)
    if (ids.some((id) => !Number.isSafeInteger(id) || id <= 0)) {
      throw new Error('Node IDs must be positive safe integers.')
    }
    if (new Set(ids).size !== ids.length) {
      throw new Error('Remove duplicate node IDs from each region.')
    }
    return ids
  }

  async function handleSaveRegions() {
    if (!reconstruction?.reconstruction_id || !readiness?.msh_sha256 || !readiness?.source_stl_sha256) return
    setError('')
    setRegionBusy(true)
    try {
      const saved = await saveFEARegionSelection(reconstruction.reconstruction_id, {
        msh_sha256: readiness.msh_sha256,
        source_stl_sha256: readiness.source_stl_sha256,
        load_node_ids: parseNodeIds(loadNodeText),
        support_node_ids: parseNodeIds(supportNodeText),
      })
      setRegionSelection(saved)
      onNotice?.('Explicit mesh node regions saved. Solver remains blocked pending engineering review.')
    } catch (err) {
      setError(err.message || 'Unable to save mesh regions.')
    } finally {
      setRegionBusy(false)
    }
  }

  async function handleReloadRegions() {
    if (!reconstruction?.reconstruction_id) return
    setRegionBusy(true)
    setError('')
    try {
      const saved = await getFEARegionSelection(reconstruction.reconstruction_id)
      setRegionSelection(saved)
      setLoadNodeText(saved.load_node_ids.join(', '))
      setSupportNodeText(saved.support_node_ids.join(', '))
    } catch (err) {
      setRegionSelection(null)
      setError(err.message || 'No current saved region selection is available.')
    } finally {
      setRegionBusy(false)
    }
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setResult(null)
    setLoading(true)
    try {
      setResult(await runFEAPreflight(buildPayload()))
    } catch (err) {
      setError(err.message || 'FEA preflight failed.')
    } finally {
      setLoading(false)
    }
  }


  const ui = deriveFeaReadinessUiState({ readiness, mesherCaps, reconstruction })
  const displayedNodeCount = tetMeshResult?.node_count ?? ui.nodeCount
  const displayedTetCount = tetMeshResult?.tetrahedron_count ?? ui.tetrahedronCount
  const displayedRegions = tetMeshResult?.connected_volume_regions ?? ui.connectedRegions
  const qualityWarnings =
    tetMeshResult?.warnings?.length ? tetMeshResult.warnings : ui.warnings
  const blockers =
    tetMeshResult?.blockers?.length ? tetMeshResult.blockers : ui.blockers
  const minRatio =
    tetMeshResult?.minimum_signed_volume_edge_ratio ??
    readiness?.minimum_signed_volume_edge_ratio ??
    null
  const meanRadiusRatio =
    tetMeshResult?.mean_radius_ratio ?? readiness?.mean_radius_ratio ?? null

  return (
    <section aria-label="FEA Engineering Readiness and Preflight" className="ws-assistant-section ws-fea-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">7.</span>
        <h3>Structural Analysis (FEA)</h3>
        <Activity aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>
      <p className="ws-muted-note">
        Checks mesher, validated tetrahedral volume mesh, and solver prerequisites. Never infers properties from images or fabricates safety results.
      </p>
      <p className="ws-validation-error" role="note">
        Solver execution is currently blocked. Load and support regions must be explicitly selected on the mesh and persisted before a run can be trusted.
      </p>

      <div className="ws-cad-status-list">
        <div className="ws-cad-status-row">
          <span>Mesher availability (Gmsh)</span>
          <StatusBadge tone={ui.mesherAvailable ? 'saved' : 'pending'}>
            {probing ? 'CHECKING' : ui.mesherAvailable ? 'AVAILABLE' : 'NOT_AVAILABLE'}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>FreeCAD</span>
          <StatusBadge tone={capabilities?.freecad?.available ? 'saved' : 'pending'}>
            {probing ? 'CHECKING' : capabilities?.freecad?.available ? 'AVAILABLE' : 'NOT_AVAILABLE'}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>CalculiX</span>
          <StatusBadge tone={capabilities?.calculix?.available ? 'saved' : 'pending'}>
            {probing ? 'CHECKING' : capabilities?.calculix?.available ? 'AVAILABLE' : 'NOT_AVAILABLE'}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>Mesh generation state</span>
          <StatusBadge tone={getFeaStatusTone(ui.meshGenerationStatus)}>
            {ui.meshGenerationStatus}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>Mesh validation state</span>
          <StatusBadge tone={getFeaStatusTone(ui.meshValidationStatus)}>
            {ui.meshValidationStatus}
          </StatusBadge>
        </div>
      </div>

      {ui.mesherVersion ? (
        <p className="ws-muted-note" style={{ marginTop: 6 }}>
          Gmsh version: <code>{ui.mesherVersion}</code>
        </p>
      ) : ui.mesherError ? (
        <p className="ws-muted-note" style={{ marginTop: 6 }}>
          {ui.mesherError}
        </p>
      ) : null}

      {ui.hasReconstruction && (
        <div className="ws-subblock" style={{ marginTop: 8 }}>
          <div className="ws-subblock-head">
            <strong>Volume Mesh &amp; Readiness ({ui.overallStatus})</strong>
            <button
              aria-label="Refresh FEA readiness"
              className="ws-subtle-button"
              disabled={meshing}
              onClick={() => refreshReadiness(reconstruction.reconstruction_id)}
              type="button"
            >
              <RefreshCw aria-hidden="true" size={12} />
            </button>
          </div>

          <div className="ws-cad-status-list">
            <div className="ws-cad-status-row">
              <span>Node count</span>
              <strong>{displayedNodeCount}</strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Tetrahedron count</span>
              <strong>{displayedTetCount}</strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Connected volume regions</span>
              <strong>{displayedRegions}</strong>
            </div>
            {minRatio !== null && (
              <div className="ws-cad-status-row">
                <span>Min signed vol-edge ratio</span>
                <strong>{Number(minRatio).toFixed(4)}</strong>
              </div>
            )}
            {meanRadiusRatio !== null && (
              <div className="ws-cad-status-row">
                <span>Mean radius ratio</span>
                <strong>{Number(meanRadiusRatio).toFixed(4)}</strong>
              </div>
            )}
          </div>

          <div className="ws-export-row" style={{ marginTop: 8 }}>
            <button
              className="ws-subtle-button"
              disabled={meshing}
              onClick={handleAuditSurface}
              type="button"
            >
              <CheckCircle2 aria-hidden="true" size={13} />
              Audit STL Surface
            </button>
            <button
              className="ws-subtle-button"
              disabled={meshing || !ui.mesherAvailable}
              onClick={handleGenerateTetrahedralMesh}
              type="button"
            >
              {meshing ? <LoaderCircle aria-hidden="true" className="ws-spin" size={13} /> : <Box aria-hidden="true" size={13} />}
              Generate Volume Mesh
            </button>
          </div>


          <div className="ws-subblock ws-fea-region-editor">
            <div className="ws-subblock-head">
              <strong>Explicit Mesh Region Mapping</strong>
              <StatusBadge tone={regionSelection ? 'saved' : 'pending'}>{regionSelection ? 'SAVED' : 'NOT MAPPED'}</StatusBadge>
            </div>
            <p className="ws-muted-note">
              Enter original Gmsh node IDs from a trusted mesh inspection workflow. This is a manual node-set editor, not a graphical 3D face picker. Do not guess IDs.
            </p>
            <label className="ws-fea-field">
              <span>Load region node IDs</span>
              <textarea value={loadNodeText} onChange={(event) => setLoadNodeText(event.target.value)} placeholder="Example: 120, 124, 128" rows={3} />
            </label>
            <label className="ws-fea-field">
              <span>Support region node IDs</span>
              <textarea value={supportNodeText} onChange={(event) => setSupportNodeText(event.target.value)} placeholder="Example: 10, 14, 18" rows={3} />
            </label>
            <p className="ws-muted-note">
              Mesh identity: {readiness?.msh_sha256 ? readiness.msh_sha256.slice(0, 16) + '…' : 'Unavailable'} · Source STL: {readiness?.source_stl_sha256 ? readiness.source_stl_sha256.slice(0, 16) + '…' : 'Unavailable'}
            </p>
            <div className="ws-export-row">
              <button className="ws-primary-button" disabled={regionBusy || readiness?.tetrahedral_mesh_validation_status !== 'VALIDATED' || !readiness?.msh_sha256 || !readiness?.source_stl_sha256} onClick={handleSaveRegions} type="button">
                {regionBusy ? <LoaderCircle className="ws-spin" size={14} /> : null} Save Node Regions
              </button>
              <button className="ws-subtle-button" disabled={regionBusy} onClick={handleReloadRegions} type="button">Reload Saved Regions</button>
            </div>
            {regionSelection && (
              <p className="ws-muted-note" role="status">
                Saved {regionSelection.load_node_ids.length} load node(s) and {regionSelection.support_node_ids.length} support node(s). Solver remains blocked until the physical meaning of these regions is independently reviewed.
              </p>
            )}
          </div>
\n          {surfaceAudit && (
            <p className="ws-muted-note" style={{ marginTop: 6 }}>
              Surface Audit: <strong>{surfaceAudit.status}</strong> ({surfaceAudit.face_count} faces, watertight: {surfaceAudit.watertight ? 'Yes' : 'No'})
            </p>
          )}

          {qualityWarnings.length > 0 && (
            <div style={{ marginTop: 6 }}>
              <h5>Quality Warnings</h5>
              <ul className="ws-limitations-list">
                {qualityWarnings.map((item, idx) => (
                  <li key={`fea-qwarn-${idx}`}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {blockers.length > 0 && (
            <div style={{ marginTop: 6 }}>
              <h5>Engineering Readiness Blockers</h5>
              <ul className="ws-limitations-list">
                {blockers.map((item, idx) => (
                  <li key={`fea-block-${idx}`}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      <form className="ws-fea-form" onSubmit={handleSubmit}>
        <strong>Material properties (user-confirmed)</strong>
        <Field label="Material name / grade" name="material_name" placeholder="Enter verified grade" type="text" value={values.material_name} onChange={update} />
        <div className="ws-fea-grid">
          <Field label="Elastic modulus (MPa)" name="elastic_modulus_mpa" value={values.elastic_modulus_mpa} onChange={update} />
          <Field label="Poisson ratio" name="poisson_ratio" value={values.poisson_ratio} onChange={update} />
          <Field label="Yield strength (MPa)" name="yield_strength_mpa" value={values.yield_strength_mpa} onChange={update} />
          <Field label="Density (kg/m³, optional)" name="density_kg_m3" value={values.density_kg_m3} onChange={update} />
        </div>
        <strong>Applied force (N)</strong>
        <div className="ws-fea-grid">
          <Field label="Force X" name="force_x_n" value={values.force_x_n} onChange={update} />
          <Field label="Force Y" name="force_y_n" value={values.force_y_n} onChange={update} />
          <Field label="Force Z" name="force_z_n" value={values.force_z_n} onChange={update} />
        </div>
        <Field label="Load application description" name="load_description" placeholder="Where and how is the force applied?" type="text" value={values.load_description} onChange={update} />
        <Field label="Support / constraint description" name="support_description" placeholder="Which faces or interfaces are constrained?" type="text" value={values.support_description} onChange={update} />

        <label className="ws-checkbox-row">
          <input
            checked={values.confirm_material_properties}
            onChange={(e) => update('confirm_material_properties', e.target.checked)}
            type="checkbox"
          />
          <span>I confirm material properties (not image-inferred)</span>
        </label>
        <label className="ws-checkbox-row">
          <input
            checked={values.confirm_loads}
            onChange={(e) => update('confirm_loads', e.target.checked)}
            type="checkbox"
          />
          <span>I confirm applied load vector &amp; target</span>
        </label>
        <label className="ws-checkbox-row">
          <input
            checked={values.confirm_supports}
            onChange={(e) => update('confirm_supports', e.target.checked)}
            type="checkbox"
          />
          <span>I confirm fixed support constraints</span>
        </label>

        <div className="ws-export-row">
          <button className="ws-primary-button" disabled={loading || probing} type="submit">
            {loading ? <LoaderCircle className="ws-spin" size={14} /> : null}
            Validate FEA Inputs
          </button>
          {ui.hasReconstruction && (
            <button
              className="ws-subtle-button"
              disabled
              title="Solver execution is blocked until verified load and support mesh regions can be selected and persisted."
              type="button"
            >
              Run Linear Static Solver (Blocked)
            </button>
          )}
        </div>
      </form>

      {error && <p className="ws-validation-error" role="alert">{error}</p>}

      {result && (
        <div className="ws-subblock" role="status">
          <div className="ws-subblock-head">
            <strong>Preflight result</strong>
            <StatusBadge tone="pending">{result.status}</StatusBadge>
          </div>
          <p className="ws-muted-note">Inputs validated: {result.inputs_validated ? 'Yes' : 'No'}. Solver execution: Not run.</p>
          {result.blockers?.map((item, index) => <p className="ws-validation-error" key={index}><AlertTriangle size={12} /> {item}</p>)}
          {result.warnings?.map((item, index) => <p className="ws-muted-note" key={index}>{item}</p>)}
          <strong>Structural safety: NOT VERIFIED</strong>
        </div>
      )}

      {solveResult && (
        <div className="ws-subblock" role="status">
          <div className="ws-subblock-head">
            <strong>FEA Solver Result</strong>
            <StatusBadge tone={getFeaStatusTone(solveResult.status)}>{solveResult.status}</StatusBadge>
          </div>
          {solveResult.status === 'SOLVED' ? (
            <div className="ws-cad-status-list">
              <div className="ws-cad-status-row">
                <span>Max displacement</span>
                <strong>{solveResult.max_displacement_mm} mm</strong>
              </div>
              <div className="ws-cad-status-row">
                <span>Max von Mises stress</span>
                <strong>{solveResult.max_von_mises_stress_mpa} MPa</strong>
              </div>
            </div>
          ) : null}
          {solveResult.blockers?.map((item, index) => (
            <p className="ws-validation-error" key={`solve-block-${index}`}><AlertTriangle size={12} /> {item}</p>
          ))}
          {solveResult.warnings?.map((item, index) => (
            <p className="ws-muted-note" key={`solve-warn-${index}`}>{item}</p>
          ))}
          <strong>Structural safety: NOT VERIFIED</strong>
        </div>
      )}
    </section>
  )
}
