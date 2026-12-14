import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Box,
  Download,
  Images,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react'
import {
  calibrateReconstruction,
  cleanupReconstructionIntermediates,
  createPlyTestFixture,
  createReconstruction,
  downloadParameterizedCadSource,
  fetchCanonicalBracketSpec,
  generateSurfaceMesh,
  getApiUrl,
  getReconstructionCapabilities,
  getReconstructionGeometry,
  getReconstructionStatus,
  updateReconstructionAssumptions,
} from '../../services/api'
import StatusBadge from '../common/StatusBadge'
import {
  classifyArtifactBadge,
  formatDataOriginLabel,
  formatRegisteredViewsSummary,
  formatTuple,
  validateImageFile,
} from '../../utils/reconstructionHelpers'

export default function ReconstructionSection({
  analysisResult = null,
  onNotice,
  onCadSourceGenerated,
  onReconstructionChange,
  reconstruction,
  singleImageFile,
}) {
  const multiInputRef = useRef(null)
  const plyPreviewInputRef = useRef(null)
  const localPlyBlobUrlRef = useRef('')
  const [mode, setMode] = useState('single_image_approx')
  const [multiFiles, setMultiFiles] = useState([])
  const [multiError, setMultiError] = useState('')
  const [capabilities, setCapabilities] = useState(null)
  const [assumptions, setAssumptions] = useState({
    profile_type: 'l_bracket',
    base_length_units: 1.6,
    flange_height_units: 1.0,
    width_units: 0.9,
    thickness_units: 0.14,
    mount_hole_diameter_units: 0.12,
    mount_hole_edge_offset_units: 0.22,
    calibrated_base_length_mm: '',
  })
  const [suggestedFromAnalysis, setSuggestedFromAnalysis] = useState('')
  const [multiviewOptions, setMultiviewOptions] = useState({
    target: 'sparse_only',
    enable_outlier_filtering: true,
    outlier_std_ratio: 2.5,
    downsample_voxel_size: '',
    surface_method: 'auto',
  })
  const [meshOptions, setMeshOptions] = useState({
    enable_outlier_filtering: true,
    outlier_std_ratio: 2.5,
    downsample_voxel_size: '',
    surface_method: 'scipy_alpha_shape',
  })
  const [calibrationInput, setCalibrationInput] = useState({
    reference_length: '100',
    units: 'millimeters',
    axis: 'bbox_max_extent',
    notes: '',
  })
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [geometryDetails, setGeometryDetails] = useState(null)
  const [cadSpecError, setCadSpecError] = useState('')
  const [requestError, setRequestError] = useState('')

  useEffect(() => {
    if (!analysisResult?.component_identification) return
    const text = `${analysisResult.component_identification.likely_component_name} ${analysisResult.component_identification.component_type}`.toLowerCase()
    let suggested = 'l_bracket'
    if (text.includes('plate') && !text.includes('bracket')) {
      suggested = 'plate'
    } else if (text.includes('block') || text.includes('cube')) {
      suggested = 'block'
    }
    setAssumptions((current) => ({ ...current, profile_type: suggested }))
    setSuggestedFromAnalysis(suggested)
  }, [analysisResult])

  useEffect(() => {
    let active = true
    getReconstructionCapabilities()
      .then((data) => {
        if (active) setCapabilities(data)
      })
      .catch(() => {
        // Capability banner stays optional if backend is offline until user triggers a job.
      })
    return () => {
      active = false
      if (localPlyBlobUrlRef.current) {
        URL.revokeObjectURL(localPlyBlobUrlRef.current)
      }
    }
  }, [])

  function revokeLocalPlyUrl() {
    if (localPlyBlobUrlRef.current) {
      URL.revokeObjectURL(localPlyBlobUrlRef.current)
      localPlyBlobUrlRef.current = ''
    }
  }

  async function handleLoadSyntheticPlyFixture(kind) {
    revokeLocalPlyUrl()
    setRequestError('')
    setGeometryDetails(null)
    setIsSubmitting(true)

    try {
      const fixture = await createPlyTestFixture(kind)
      onReconstructionChange(fixture)
      setGeometryDetails(fixture.geometry_metadata ?? null)
      onNotice?.(`Loaded synthetic ${kind === 'mesh' ? 'mesh' : 'point-cloud'} PLY test fixture.`)
    } catch (error) {
      const msg = error?.message || 'Unable to load synthetic PLY fixture.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleOpenCadSource() {
    if (!reconstruction?.reconstruction_id || reconstruction.status !== 'completed') return
    setRequestError('')
    setIsSubmitting(true)
    try {
      const blob = await downloadParameterizedCadSource(reconstruction.reconstruction_id)
      const source = await blob.text()
      const fileName = `revivo_bracket_${reconstruction.reconstruction_id.slice(0, 8)}.scad`
      onCadSourceGenerated?.(fileName, source)
      onNotice?.('Opened editable OpenSCAD concept source in the code editor. Dimensions remain assumptions, not verified measurements.')
    } catch (error) {
      const message = error?.message || 'Unable to open OpenSCAD source.'
      setRequestError(message)
      onNotice?.(message)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleDownloadCadSource() {
    if (!reconstruction?.reconstruction_id || reconstruction.status !== 'completed') return
    setRequestError('')
    setIsSubmitting(true)
    try {
      const blob = await downloadParameterizedCadSource(reconstruction.reconstruction_id)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `revivo_bracket_${reconstruction.reconstruction_id.slice(0, 8)}.scad`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      onNotice?.('Downloaded editable OpenSCAD concept source. Verify all dimensions and assumptions before engineering use.')
    } catch (error) {
      const message = error?.message || 'Unable to download OpenSCAD source.'
      setRequestError(message)
      onNotice?.(message)
    } finally {
      setIsSubmitting(false)
    }
  }
  async function handleCleanupIntermediates() {
    if (!reconstruction?.reconstruction_id) return
    setRequestError('')
    setIsSubmitting(true)

    try {
      const cleaned = await cleanupReconstructionIntermediates(reconstruction.reconstruction_id)
      onReconstructionChange({
        ...reconstruction,
        intermediate_artifacts_retained: cleaned.intermediate_artifacts_retained,
      })
      onNotice?.(
        cleaned.removed_paths?.length > 0
          ? `Removed intermediate artifacts (${cleaned.removed_paths.join(', ')}); final model preserved.`
          : 'No intermediate artifacts remained on disk.',
      )
    } catch (error) {
      const msg = error?.message || 'Unable to remove intermediate artifacts.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  function handleLocalPlySelected(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return

    if (!file.name.toLowerCase().endsWith('.ply')) {
      setRequestError('Unsupported PLY preview file. Choose a .ply file.')
      return
    }
    if (file.size === 0) {
      setRequestError('Selected PLY file is empty.')
      return
    }
    if (file.size > 25 * 1024 * 1024) {
      setRequestError('Selected PLY file exceeds the 25 MB local preview limit.')
      return
    }

    revokeLocalPlyUrl()
    const blobUrl = URL.createObjectURL(file)
    localPlyBlobUrlRef.current = blobUrl
    setRequestError('')
    setGeometryDetails(null)

    onReconstructionChange({
      reconstruction_id: `local-${Date.now()}`,
      mode: 'local_ply_preview',
      status: 'completed',
      local_blob_url: blobUrl,
      model_file_url: blobUrl,
      model_format: 'ply',
      available_formats: ['ply'],
      model_units: 'arbitrary_model_units',
      scale_calibration_status: 'uncalibrated',
      reconstruction_method: `Local PLY viewer preview (${file.name}); NOT reconstructed from server`,
      known_limitations: [
        'Local PLY file preview only; geometry is not validated or stored on the backend.',
        'Model units are uncalibrated.',
      ],
      processing_errors: [],
      is_synthetic_test_fixture: true,
    })
    onNotice?.(`Previewing local PLY file: ${file.name}`)
  }

  function handleMultiFilesSelected(event) {
    const incoming = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (incoming.length === 0) return

    for (const file of incoming) {
      const err = validateImageFile(file)
      if (err) {
        setMultiError(err)
        return
      }
    }
    setMultiError('')
    setMultiFiles((current) => [...current, ...incoming].slice(0, 24))
  }

  function moveMultiFile(index, delta) {
    setMultiFiles((current) => {
      const targetIndex = index + delta
      if (targetIndex < 0 || targetIndex >= current.length) return current
      const next = [...current]
      const [moved] = next.splice(index, 1)
      next.splice(targetIndex, 0, moved)
      return next
    })
  }

  function removeMultiFile(index) {
    setMultiFiles((current) => current.filter((_, idx) => idx !== index))
  }

  const reconstructionRef = useRef(reconstruction)
  reconstructionRef.current = reconstruction

  useEffect(() => {
    if (assumptions.profile_type !== 'l_bracket') {
      setCadSpecError('')
      return undefined
    }

    const base = Number(assumptions.base_length_units)
    const height = Number(assumptions.flange_height_units)
    const width = Number(assumptions.width_units)
    const thickness = Number(assumptions.thickness_units)
    const diameter = Number(assumptions.mount_hole_diameter_units)
    const offset = Number(assumptions.mount_hole_edge_offset_units)
    if (![base, height, width, thickness, diameter, offset].every((v) => Number.isFinite(v) && v > 0)) {
      setCadSpecError('All L-bracket and mounting-hole dimensions must be positive numbers.')
      return undefined
    }

    let cancelled = false
    const timer = window.setTimeout(async () => {
      try {
        const applyCal = Boolean(String(assumptions.calibrated_base_length_mm ?? '').trim())
        const spec = await fetchCanonicalBracketSpec(buildAssumptionsPayload(), {
          applyCalibration: applyCal,
        })
        if (cancelled) return
        setCadSpecError('')
        const currentRecon = reconstructionRef.current
        if (currentRecon?.mode === 'single_image_approx' && currentRecon?.status === 'completed') {
          onReconstructionChange({
            ...currentRecon,
            cad_geometry_spec: spec,
          })
        }
      } catch (error) {
        if (cancelled) return
        if (error?.status === 422 || error?.status === 400) {
          setCadSpecError(error.message)
        }
      }
    }, 150)

    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assumptions])

  function updateAssumptionField(field, value) {
    const nextValue =
      field === 'profile_type' || field === 'calibrated_base_length_mm'
        ? value
        : Number(value)
    setAssumptions((current) => ({ ...current, [field]: nextValue }))

    // Keep the concept viewport assumptions aligned while editing;
    // canonical geometry spec & CAD report refresh from backend endpoints.
    if (reconstruction?.mode === 'single_image_approx' && reconstruction?.status === 'completed') {
      const validNumeric =
        field === 'profile_type' ||
        field === 'calibrated_base_length_mm' ||
        (Number.isFinite(nextValue) && nextValue > 0)
      if (validNumeric) {
        onReconstructionChange({
          ...reconstruction,
          cad_report: null,
          editable_assumptions: {
            ...(reconstruction.editable_assumptions || buildAssumptionsPayload()),
            [field]: field === 'calibrated_base_length_mm' && value === '' ? null : nextValue,
          },
        })
      }
    }
  }

  function buildAssumptionsPayload() {
    const rawCal = String(assumptions.calibrated_base_length_mm ?? '').trim()
    return {
      profile_type: assumptions.profile_type,
      base_length_units: Number(assumptions.base_length_units),
      flange_height_units: Number(assumptions.flange_height_units),
      width_units: Number(assumptions.width_units),
      thickness_units: Number(assumptions.thickness_units),
      mount_hole_diameter_units: Number(assumptions.mount_hole_diameter_units),
      mount_hole_edge_offset_units: Number(assumptions.mount_hole_edge_offset_units),
      calibrated_base_length_mm: rawCal ? Number(rawCal) : null,
    }
  }

  async function pollUntilSettled(reconstructionId) {
    for (let attempt = 0; attempt < 90; attempt += 1) {
      const statusData = await getReconstructionStatus(reconstructionId)
      onReconstructionChange(statusData)

      if (statusData.status === 'completed') {
        try {
          const geo = await getReconstructionGeometry(reconstructionId)
          setGeometryDetails(geo)
        } catch {
          setGeometryDetails(statusData.geometry_metadata ?? null)
        }
        return statusData
      }

      if (statusData.status === 'failed') {
        setGeometryDetails(null)
        return statusData
      }

      await new Promise((resolve) => window.setTimeout(resolve, attempt === 0 ? 80 : 250))
    }

    throw new Error('Reconstruction polling timed out before completion.')
  }

  async function handleStartReconstruction() {
    const files = mode === 'single_image_approx'
      ? (singleImageFile ? [singleImageFile] : [])
      : multiFiles

    if (mode === 'single_image_approx' && files.length !== 1) {
      setRequestError('Select 1 JPG, JPEG, or PNG image in Section 1 first.')
      return
    }
    if (mode === 'multi_view_photogrammetry' && files.length < 2) {
      setRequestError('Select at least 2 ordered JPG, JPEG, or PNG images for multi-view mode.')
      return
    }

    setRequestError('')
    setGeometryDetails(null)
    setIsSubmitting(true)

    try {
      const created = await createReconstruction({
        mode,
        files,
        assumptions: mode === 'single_image_approx' ? buildAssumptionsPayload() : undefined,
        multiviewOptions: mode === 'multi_view_photogrammetry' ? multiviewOptions : undefined,
      })
      onReconstructionChange(created)
      const finalJob = await pollUntilSettled(created.reconstruction_id)
      if (finalJob.status === 'completed') {
        onNotice?.('3D reconstruction completed and loaded into the Original Design viewport.')
      } else {
        onNotice?.(finalJob.processing_errors?.[0] || '3D reconstruction failed.')
      }
    } catch (error) {
      const msg = error?.message || 'Unable to run 3D reconstruction.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleCleanupIntermediates() {
    if (!reconstruction?.reconstruction_id) return
    setRequestError('')
    setIsSubmitting(true)

    try {
      const cleaned = await cleanupReconstructionIntermediates(reconstruction.reconstruction_id)
      onReconstructionChange({
        ...reconstruction,
        intermediate_artifacts_retained: cleaned.intermediate_artifacts_retained,
      })
      onNotice?.(
        cleaned.removed_paths?.length > 0
          ? `Removed intermediate artifacts (${cleaned.removed_paths.join(', ')}); final model preserved.`
          : 'No intermediate artifacts remained on disk.',
      )
    } catch (error) {
      const msg = error?.message || 'Unable to remove intermediate artifacts.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleUpdateAssumptions() {
    if (!reconstruction?.reconstruction_id || reconstruction.mode !== 'single_image_approx') return
    setRequestError('')
    setIsSubmitting(true)

    try {
      const updated = await updateReconstructionAssumptions(
        reconstruction.reconstruction_id,
        buildAssumptionsPayload(),
      )
      onReconstructionChange(updated)
      setGeometryDetails(updated.geometry_metadata ?? null)
      onNotice?.('Updated approximate mesh using edited assumptions.')
    } catch (error) {
      const msg = error?.message || 'Unable to update approximate mesh assumptions.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleGenerateSurfaceMesh() {
    if (!reconstruction?.reconstruction_id) return
    setRequestError('')
    setIsSubmitting(true)

    try {
      const rawVoxel = String(meshOptions.downsample_voxel_size ?? '').trim()
      const updated = await generateSurfaceMesh(reconstruction.reconstruction_id, {
        enable_outlier_filtering: Boolean(meshOptions.enable_outlier_filtering),
        outlier_std_ratio: Number(meshOptions.outlier_std_ratio) || 2.5,
        downsample_voxel_size: rawVoxel && Number(rawVoxel) > 0 ? Number(rawVoxel) : null,
        surface_method: meshOptions.surface_method,
      })
      const meshArtifact = updated.artifacts?.find((a) => a.artifact_kind === 'surface_mesh') || null
      onReconstructionChange({
        ...updated,
        selected_artifact: meshArtifact,
      })
      setGeometryDetails(updated.geometry_metadata ?? null)
      onNotice?.(
        `Generated surface mesh (${updated.surface_mesh_report?.face_count ?? 0} faces, ${
          updated.surface_mesh_report?.is_watertight ? 'watertight' : 'open shell'
        }).`,
      )
    } catch (error) {
      const msg = error?.message || 'Surface mesh generation failed.'
      setRequestError(msg)
      onNotice?.(msg)
      try {
        const refreshed = await getReconstructionStatus(reconstruction.reconstruction_id)
        onReconstructionChange(refreshed)
      } catch {
        // Keep current state if status refresh fails.
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  function handleInspectArtifact(artifact) {
    if (!reconstruction || !artifact) return
    onReconstructionChange({
      ...reconstruction,
      selected_artifact: artifact,
    })
    onNotice?.(`Inspecting ${artifact.label} in Original Design viewport.`)
  }

  async function handleApplyScaleCalibration() {
    if (!reconstruction?.reconstruction_id) return
    const refVal = Number(calibrationInput.reference_length)
    if (!Number.isFinite(refVal) || refVal <= 0) {
      setRequestError('Enter a positive reference length (> 0) before applying scale calibration.')
      return
    }
    setRequestError('')
    setIsSubmitting(true)

    try {
      const updated = await calibrateReconstruction(reconstruction.reconstruction_id, {
        reference_length: refVal,
        units: calibrationInput.units,
        axis: calibrationInput.axis,
        notes: calibrationInput.notes.trim() || null,
      })
      const calArtifact = updated.artifacts?.find((a) => a.artifact_kind === 'calibrated_model') || null
      onReconstructionChange({
        ...updated,
        selected_artifact: calArtifact,
      })
      setGeometryDetails(updated.geometry_metadata ?? null)
      onNotice?.(
        `Applied user reference scale (${refVal} ${calibrationInput.units} on ${calibrationInput.axis}).`,
      )
    } catch (error) {
      const msg = error?.message || 'Unable to apply scale calibration.'
      setRequestError(msg)
      onNotice?.(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  const activeGeo = geometryDetails || reconstruction?.geometry_metadata
  const jobStatus = reconstruction?.status
  const canUpdateAssumptions =
    mode === 'single_image_approx' &&
    reconstruction?.mode === 'single_image_approx' &&
    reconstruction?.status === 'completed'

  const statusTone =
    jobStatus === 'completed'
      ? 'saved'
      : jobStatus === 'failed' || jobStatus === 'processing' || jobStatus === 'queued'
        ? 'unsaved'
        : 'pending'

  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">3.</span>
        <h3>3D Reconstruction &amp; Geometry</h3>
        <StatusBadge tone={statusTone}>
          {!jobStatus && 'Not reconstructed'}
          {jobStatus === 'queued' && 'Queued'}
          {jobStatus === 'processing' && 'Processing…'}
          {jobStatus === 'completed' && 'Mesh ready'}
          {jobStatus === 'failed' && 'Failed'}
        </StatusBadge>
      </div>

      <div className="ws-recon-mode-group" role="radiogroup" aria-label="Reconstruction mode">
        <label className={`ws-recon-mode-option${mode === 'single_image_approx' ? ' is-selected' : ''}`}>
          <input
            checked={mode === 'single_image_approx'}
            disabled={isSubmitting}
            name="recon-mode"
            onChange={() => setMode('single_image_approx')}
            type="radio"
            value="single_image_approx"
          />
          <div>
            <strong>Mode A: Single-Image Approx.</strong>
            <span>Editable visual mesh · uncalibrated scale</span>
          </div>
        </label>
        <label className={`ws-recon-mode-option${mode === 'multi_view_photogrammetry' ? ' is-selected' : ''}`}>
          <input
            checked={mode === 'multi_view_photogrammetry'}
            disabled={isSubmitting}
            name="recon-mode"
            onChange={() => setMode('multi_view_photogrammetry')}
            type="radio"
            value="multi_view_photogrammetry"
          />
          <div>
            <strong>Mode B: Multi-View (COLMAP)</strong>
            <span>
              {capabilities
                ? capabilities.colmap_available
                  ? `Ordered photo set · ${capabilities.colmap_version || 'COLMAP operational'}`
                  : 'Ordered photo set · COLMAP not operational on host'
                : 'Ordered photo set · SfM photogrammetry'}
              {capabilities?.colmap_cpu_only_default ? ' · CPU-safe defaults' : ''}
            </span>
          </div>
        </label>
      </div>

      {mode === 'multi_view_photogrammetry' && capabilities && (
        <div className="ws-subblock" style={{ marginTop: 8 }}>
          <div className="ws-subblock-head">
            <strong>COLMAP Runtime Status</strong>
            <span className="ws-provenance-tag ws-provenance-tag--user_provided">
              {capabilities.colmap_available ? 'operational' : 'unavailable'}
            </span>
          </div>
          <p className="ws-muted-note">
            {capabilities.colmap_available
              ? `${capabilities.colmap_version || 'COLMAP CLI operational'} (${capabilities.colmap_executable_configured})`
              : capabilities.colmap_error ||
                'COLMAP CLI is unavailable or failed execution verification on the backend host.'}
          </p>
          <p className="ws-muted-note">
            CUDA GPU:{' '}
            {capabilities.cuda_available
              ? capabilities.cuda_device_name || 'Detected'
              : 'Not detected'}{' '}
            · Dense Stereo: {capabilities.colmap_dense_stereo_reason || 'Unknown'}
          </p>
          {capabilities.colmap_commands_verified?.length > 0 && (
            <p className="ws-muted-note">
              Verified commands: {capabilities.colmap_commands_verified.join(', ')}
            </p>
          )}
        </div>
      )}

      {mode === 'single_image_approx' ? (
        <div className="ws-recon-assumptions">
          <div className="ws-subblock-head">
            <strong>Assumed Proportions (Editable)</strong>
            <span className="ws-provenance-tag ws-provenance-tag--user_provided">assumed</span>
          </div>
          <p className="ws-muted-note">
            Source: {singleImageFile ? singleImageFile.name : 'Select an image in Section 1 above'}.{' '}
            {assumptions.calibrated_base_length_mm
              ? 'Scaled from user-supplied base length (mm).'
              : <>Units are <code>arbitrary_model_units</code> (not mm).</>}
            {suggestedFromAnalysis && ` Default profile suggested from Gemini analysis (${suggestedFromAnalysis}, assumed).`}
          </p>
          <div className="ws-context-fields">
            <label className="ws-field-row" htmlFor="recon-profile">
              <span>Profile Shape</span>
              <select
                disabled={isSubmitting}
                id="recon-profile"
                onChange={(e) => updateAssumptionField('profile_type', e.target.value)}
                value={assumptions.profile_type}
              >
                <option value="l_bracket">L-bracket approx.</option>
                <option value="plate">Flat plate</option>
                <option value="block">Rectangular block</option>
              </select>
            </label>
            <label className="ws-field-row" htmlFor="recon-base-length">
              <span>Base Length (units)</span>
              <input
                disabled={isSubmitting}
                id="recon-base-length"
                max="20"
                min="0.2"
                onChange={(e) => updateAssumptionField('base_length_units', e.target.value)}
                step="0.1"
                type="number"
                value={assumptions.base_length_units}
              />
            </label>
            <label className="ws-field-row" htmlFor="recon-flange-height">
              <span>Flange Height (units)</span>
              <input
                disabled={isSubmitting || assumptions.profile_type === 'plate'}
                id="recon-flange-height"
                max="20"
                min="0.2"
                onChange={(e) => updateAssumptionField('flange_height_units', e.target.value)}
                step="0.1"
                type="number"
                value={assumptions.flange_height_units}
              />
            </label>
            <label className="ws-field-row" htmlFor="recon-width">
              <span>Width / Depth (units)</span>
              <input
                disabled={isSubmitting}
                id="recon-width"
                max="20"
                min="0.2"
                onChange={(e) => updateAssumptionField('width_units', e.target.value)}
                step="0.1"
                type="number"
                value={assumptions.width_units}
              />
            </label>
            <label className="ws-field-row" htmlFor="recon-thickness">
              <span>Thickness (units)</span>
              <input
                disabled={isSubmitting || assumptions.profile_type === 'block'}
                id="recon-thickness"
                max="5"
                min="0.04"
                onChange={(e) => updateAssumptionField('thickness_units', e.target.value)}
                step="0.02"
                type="number"
                value={assumptions.thickness_units}
              />
            </label>
            <label className="ws-field-row" htmlFor="recon-hole-diameter">
              <span>Mounting Hole Diameter (units)</span>
              <input
                disabled={isSubmitting || assumptions.profile_type !== 'l_bracket'}
                id="recon-hole-diameter"
                max="2"
                min="0.02"
                onChange={(e) => updateAssumptionField('mount_hole_diameter_units', e.target.value)}
                step="0.02"
                type="number"
                value={assumptions.mount_hole_diameter_units}
              />
            </label>
            <label className="ws-field-row" htmlFor="recon-hole-offset">
              <span>Hole Edge Offset (units)</span>
              <input
                disabled={isSubmitting || assumptions.profile_type !== 'l_bracket'}
                id="recon-hole-offset"
                max="5"
                min="0.02"
                onChange={(e) => updateAssumptionField('mount_hole_edge_offset_units', e.target.value)}
                step="0.02"
                type="number"
                value={assumptions.mount_hole_edge_offset_units}
              />
            </label>
            {cadSpecError && (
              <p className="ws-validation-error" role="alert">
                {cadSpecError}
              </p>
            )}
            <label className="ws-field-row" htmlFor="recon-calibrated-mm">
              <span>Ref. Base Length (mm, opt.)</span>
              <input
                disabled={isSubmitting}
                id="recon-calibrated-mm"
                max="5000"
                min="1"
                onChange={(e) => updateAssumptionField('calibrated_base_length_mm', e.target.value)}
                placeholder="Uncalibrated"
                step="1"
                type="number"
                value={assumptions.calibrated_base_length_mm}
              />
            </label>
          </div>
        </div>
      ) : (
        <div className="ws-recon-multiview">
          <div className="ws-upload-actions">
            <button
              className="ws-subtle-button"
              disabled={isSubmitting}
              onClick={() => multiInputRef.current?.click()}
              type="button"
            >
              <Images aria-hidden="true" size={14} />
              Add Ordered Views ({multiFiles.length})
            </button>
            {multiFiles.length > 0 && (
              <button
                className="ws-subtle-button"
                disabled={isSubmitting}
                onClick={() => setMultiFiles([])}
                type="button"
              >
                Clear
              </button>
            )}
          </div>
          <input
            accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            aria-label="Choose multi-view product images"
            className="ws-visually-hidden"
            multiple
            onChange={handleMultiFilesSelected}
            ref={multiInputRef}
            type="file"
          />
          {multiError && (
            <p className="ws-validation-error" role="alert">
              {multiError}
            </p>
          )}
          {multiFiles.length > 0 && (
            <ul className="ws-multiview-list">
              {multiFiles.map((file, idx) => (
                <li key={`${file.name}-${idx}`}>
                  <span className="ws-view-order">#{idx + 1}</span>
                  <span className="ws-view-name" title={file.name}>
                    {file.name}
                  </span>
                  <div className="ws-view-actions">
                    <button
                      aria-label={`Move view ${idx + 1} up`}
                      className="ws-icon-button"
                      disabled={idx === 0 || isSubmitting}
                      onClick={() => moveMultiFile(idx, -1)}
                      type="button"
                    >
                      <ArrowUp size={12} />
                    </button>
                    <button
                      aria-label={`Move view ${idx + 1} down`}
                      className="ws-icon-button"
                      disabled={idx === multiFiles.length - 1 || isSubmitting}
                      onClick={() => moveMultiFile(idx, 1)}
                      type="button"
                    >
                      <ArrowDown size={12} />
                    </button>
                    <button
                      aria-label={`Remove view ${idx + 1}`}
                      className="ws-icon-button"
                      disabled={isSubmitting}
                      onClick={() => removeMultiFile(idx)}
                      type="button"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          <div className="ws-context-fields" style={{ marginTop: 8 }}>
            <label className="ws-field-row" htmlFor="mv-target">
              <span>Pipeline Target</span>
              <select
                disabled={isSubmitting}
                id="mv-target"
                onChange={(e) =>
                  setMultiviewOptions((curr) => ({ ...curr, target: e.target.value }))
                }
                value={multiviewOptions.target}
              >
                <option value="sparse_only">Sparse SfM Point Cloud Only</option>
                <option value="dense_point_cloud">Dense MVS + Point Cloud Filtering</option>
                <option value="dense_and_mesh">Dense MVS + Surface Mesh Generation</option>
              </select>
            </label>
            {multiviewOptions.target !== 'sparse_only' && (
              <>
                <label className="ws-field-row" htmlFor="mv-voxel-size">
                  <span>Voxel Downsample (opt.)</span>
                  <input
                    disabled={isSubmitting}
                    id="mv-voxel-size"
                    max="10"
                    min="0.001"
                    onChange={(e) =>
                      setMultiviewOptions((curr) => ({
                        ...curr,
                        downsample_voxel_size: e.target.value,
                      }))
                    }
                    placeholder="Off"
                    step="0.01"
                    type="number"
                    value={multiviewOptions.downsample_voxel_size}
                  />
                </label>
                <label className="ws-field-row" htmlFor="mv-surface-method">
                  <span>Surface Mesh Method</span>
                  <select
                    disabled={isSubmitting || multiviewOptions.target !== 'dense_and_mesh'}
                    id="mv-surface-method"
                    onChange={(e) =>
                      setMultiviewOptions((curr) => ({ ...curr, surface_method: e.target.value }))
                    }
                    value={multiviewOptions.surface_method}
                  >
                    <option value="auto">Auto (CPU SciPy Alpha-Shape)</option>
                    <option value="scipy_alpha_shape">SciPy Alpha-Shape (CPU)</option>
                    <option value="colmap_poisson">COLMAP Poisson Mesher</option>
                  </select>
                </label>
              </>
            )}
          </div>
        </div>
      )}

      <div className="ws-recon-actions">
        <button
          className="ws-analyze-button"
          disabled={
            isSubmitting ||
            (mode === 'single_image_approx'
              ? !singleImageFile || Boolean(cadSpecError)
              : multiFiles.length < 2)
          }
          onClick={handleStartReconstruction}
          type="button"
        >
          {isSubmitting ? (
            <>
              <LoaderCircle aria-hidden="true" className="ws-spin" size={15} />
              Reconstructing…
            </>
          ) : (
            <>
              <Box aria-hidden="true" size={15} />
              Start 3D Reconstruction
            </>
          )}
        </button>

        {canUpdateAssumptions && (
          <button
            className="ws-subtle-button ws-recon-secondary-btn"
            disabled={isSubmitting || Boolean(cadSpecError)}
            onClick={handleUpdateAssumptions}
            type="button"
          >
            <RefreshCw aria-hidden="true" size={13} />
            Update Approximation
          </button>
        )}

        {reconstruction && (
          <button
            className="ws-subtle-button ws-recon-secondary-btn"
            disabled={isSubmitting}
            onClick={() => {
              revokeLocalPlyUrl()
              onReconstructionChange(null)
              setGeometryDetails(null)
            }}
            type="button"
          >
            <RotateCcw aria-hidden="true" size={13} />
            Show Sample Model
          </button>
        )}
      </div>

      <div className="ws-subblock" style={{ marginTop: 10 }}>
        <div className="ws-subblock-head">
          <strong>PLY Viewer &amp; Synthetic Test Fixtures</strong>
          <span className="ws-provenance-tag ws-provenance-tag--estimated">test_fixture</span>
        </div>
        <p className="ws-muted-note">
          Test PLY point clouds &amp; meshes independently of COLMAP (labeled as synthetic test geometry, not reconstructed products).
        </p>
        <div className="ws-export-row">
          <button
            className="ws-subtle-button"
            disabled={isSubmitting}
            onClick={() => handleLoadSyntheticPlyFixture('point_cloud')}
            type="button"
          >
            Load Synthetic PLY Point Cloud
          </button>
          <button
            className="ws-subtle-button"
            disabled={isSubmitting}
            onClick={() => handleLoadSyntheticPlyFixture('mesh')}
            type="button"
          >
            Load Synthetic PLY Mesh
          </button>
          <button
            className="ws-subtle-button"
            disabled={isSubmitting}
            onClick={() => handleLoadSyntheticPlyFixture('dense_point_cloud')}
            type="button"
          >
            Load Synthetic Dense Cloud
          </button>
          <button
            className="ws-subtle-button"
            disabled={isSubmitting}
            onClick={() => plyPreviewInputRef.current?.click()}
            type="button"
          >
            Preview Local .ply File
          </button>
          <input
            accept=".ply"
            aria-label="Preview local PLY file"
            className="ws-visually-hidden"
            onChange={handleLocalPlySelected}
            ref={plyPreviewInputRef}
            type="file"
          />
        </div>
      </div>

      {requestError && (
        <div className="ws-analysis-error" role="alert" style={{ marginTop: 8 }}>
          <div className="ws-analysis-error-head">
            <AlertTriangle aria-hidden="true" size={15} />
            <strong>Reconstruction Request Error</strong>
          </div>
          <p>{requestError}</p>
        </div>
      )}

      {reconstruction?.status === 'failed' && (
        <div className="ws-analysis-error" role="alert" style={{ marginTop: 8 }}>
          <div className="ws-analysis-error-head">
            <AlertTriangle aria-hidden="true" size={15} />
            <strong>Reconstruction Failed</strong>
          </div>
          {(reconstruction.source_image_count ?? reconstruction.source_images?.length) > 0 && (
            <p className="ws-muted-note">
              Source views: {reconstruction.source_image_count ?? reconstruction.source_images.length}
              {reconstruction.registered_image_count !== null &&
              reconstruction.registered_image_count !== undefined
                ? ` · Registered views: ${reconstruction.registered_image_count}`
                : ''}
            </p>
          )}
          {reconstruction.processing_errors?.map((err, idx) => (
            <p key={`recon-err-${idx}`}>{err}</p>
          ))}
          {reconstruction.colmap_diagnostics?.length > 0 && (
            <ul className="ws-limitations-list" style={{ marginTop: 6 }}>
              {reconstruction.colmap_diagnostics.slice(-4).map((diag, idx) => (
                <li key={`recon-diag-${idx}`}>{diag}</li>
              ))}
            </ul>
          )}
          {reconstruction.stages?.length > 0 && (
            <div className="ws-subblock" style={{ marginTop: 6 }}>
              <strong>Stage Execution Log</strong>
              <ul className="ws-limitations-list">
                {reconstruction.stages.map((st, idx) => (
                  <li key={`fail-stage-${idx}`}>
                    <strong>{st.stage}</strong>: {st.status}
                    {st.exit_code !== null && st.exit_code !== undefined ? ` (exit ${st.exit_code})` : ''}
                    {st.duration_seconds !== null && st.duration_seconds !== undefined
                      ? ` · ${st.duration_seconds}s`
                      : ''}
                    {st.error ? ` — ${st.error}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {reconstruction.artifacts?.length > 0 && (
            <div className="ws-subblock" style={{ marginTop: 6 }}>
              <strong>Verified Artifacts Preserved Before Failure</strong>
              <div className="ws-export-row" style={{ marginTop: 4 }}>
                {reconstruction.artifacts.map((art) => (
                  <button
                    className="ws-subtle-button"
                    key={art.artifact_kind}
                    onClick={() => handleInspectArtifact(art)}
                    type="button"
                  >
                    Inspect {art.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {reconstruction?.status === 'completed' && activeGeo && (
        <div className="ws-result-card" style={{ marginTop: 8 }}>
          <div className="ws-result-card-head">
            <h4>Geometry Metadata</h4>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <span
                className={`ws-provenance-tag ${
                  reconstruction.is_synthetic_test_fixture
                    ? 'ws-provenance-tag--estimated'
                    : 'ws-provenance-tag--calculated'
                }`}
              >
                {formatDataOriginLabel(reconstruction.quality_report, reconstruction)}
              </span>
              {reconstruction.is_synthetic_test_fixture && (
                <span className="ws-provenance-tag ws-provenance-tag--estimated">
                  synthetic_test_fixture
                </span>
              )}
              <span className="ws-provenance-tag ws-provenance-tag--calculated">
                {activeGeo.scale_calibration_status}
              </span>
            </div>
          </div>
          <dl className="ws-analysis-fields">
            <div>
              <dt>Method</dt>
              <dd>{reconstruction.reconstruction_method}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{reconstruction.status}</dd>
            </div>
            <div>
              <dt>Scale Calibration</dt>
              <dd>{activeGeo.scale_calibration_status}</dd>
            </div>
            {(reconstruction.source_image_count !== null &&
              reconstruction.source_image_count !== undefined) ||
            reconstruction.source_images?.length > 0 ? (
              <div>
                <dt>Source Images</dt>
                <dd>{reconstruction.source_image_count ?? reconstruction.source_images.length}</dd>
              </div>
            ) : null}
            {reconstruction.mode === 'multi_view_photogrammetry' && (
              <div>
                <dt>Registered Images</dt>
                <dd>{formatRegisteredViewsSummary(reconstruction)}</dd>
              </div>
            )}
            <div>
              <dt>Model Units</dt>
              <dd>{activeGeo.model_units}</dd>
            </div>
            <div>
              <dt>Vertices / Faces</dt>
              <dd>
                {activeGeo.vertex_count ?? '—'} verts · {activeGeo.face_count ?? '—'} faces
                {activeGeo.point_count ? ` (${activeGeo.point_count} pts)` : ''}
              </dd>
            </div>
            {activeGeo.bounding_box && (
              <>
                <div>
                  <dt>Dimensions (X×Y×Z)</dt>
                  <dd>{formatTuple(activeGeo.bounding_box.dimensions)}</dd>
                </div>
                <div>
                  <dt>BBox Min</dt>
                  <dd>[{formatTuple(activeGeo.bounding_box.min_corner)}]</dd>
                </div>
                <div>
                  <dt>BBox Max</dt>
                  <dd>[{formatTuple(activeGeo.bounding_box.max_corner)}]</dd>
                </div>
              </>
            )}
            {activeGeo.cleanup_report && (
              <div>
                <dt>Mesh Cleanup</dt>
                <dd>
                  {activeGeo.cleanup_report.is_watertight ? 'Watertight' : 'Open shell'} ·{' '}
                  {activeGeo.cleanup_report.merged_vertices} merged verts
                </dd>
              </div>
            )}
          </dl>

          {reconstruction.artifacts?.length > 0 && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Sparse / Dense / Mesh Artifacts</strong>
                <span className="ws-provenance-tag ws-provenance-tag--calculated">
                  {reconstruction.artifacts.length} artifacts
                </span>
              </div>
              <ul className="ws-analysis-list">
                {reconstruction.artifacts.map((art) => {
                  const isActiveArtifact =
                    reconstruction.selected_artifact?.artifact_kind === art.artifact_kind
                  return (
                    <li key={art.artifact_kind}>
                      <div className="ws-subblock-head">
                        <strong>{art.label}</strong>
                        <span className="ws-provenance-tag ws-provenance-tag--calculated">
                          {classifyArtifactBadge(art.artifact_kind)}
                        </span>
                      </div>
                      <p className="ws-muted-note">
                        {art.geometry_type === 'triangle_mesh'
                          ? `${art.vertex_count ?? '—'} verts · ${art.face_count ?? '—'} faces`
                          : `${art.point_count ?? art.vertex_count ?? '—'} points (not a mesh)`}
                        {art.is_source_preserved ? ' · unmodified source preserved' : ''}
                      </p>
                      <div className="ws-export-row" style={{ marginTop: 4 }}>
                        <button
                          className="ws-subtle-button"
                          disabled={isSubmitting || isActiveArtifact}
                          onClick={() => handleInspectArtifact(art)}
                          type="button"
                        >
                          {isActiveArtifact ? 'Viewing in 3D' : 'Inspect in 3D'}
                        </button>
                        {art.available_formats?.map((fmt) => (
                          <a
                            className="ws-subtle-button"
                            download={`rivivo_${reconstruction.reconstruction_id.slice(0, 8)}_${art.artifact_kind}.${fmt}`}
                            href={getApiUrl(
                              `/api/reconstructions/${reconstruction.reconstruction_id}/model?artifact=${art.artifact_kind}&format=${fmt}`,
                            )}
                            key={`${art.artifact_kind}-${fmt}`}
                          >
                            <Download aria-hidden="true" size={12} />
                            {fmt.toUpperCase()}
                          </a>
                        ))}
                      </div>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}

          {reconstruction.mode !== 'single_image_approx' &&
            reconstruction.mode !== 'local_ply_preview' && (
              <div className="ws-subblock">
                <div className="ws-subblock-head">
                  <strong>Point-Cloud Filter &amp; Surface Meshing</strong>
                  <span className="ws-provenance-tag ws-provenance-tag--calculated">cpu_scipy</span>
                </div>
                <p className="ws-muted-note">
                  Removes invalid NaN/Inf points, optional outliers/downsampling, preserves original source PLY, and builds validated surface triangles.
                </p>
                <div className="ws-context-fields" style={{ marginTop: 6 }}>
                  <label className="ws-field-row" htmlFor="mesh-outlier-toggle">
                    <span>Outlier Removal</span>
                    <input
                      checked={meshOptions.enable_outlier_filtering}
                      disabled={isSubmitting}
                      id="mesh-outlier-toggle"
                      onChange={(e) =>
                        setMeshOptions((curr) => ({
                          ...curr,
                          enable_outlier_filtering: e.target.checked,
                        }))
                      }
                      type="checkbox"
                    />
                  </label>
                  <label className="ws-field-row" htmlFor="mesh-voxel-size">
                    <span>Voxel Downsample (opt.)</span>
                    <input
                      disabled={isSubmitting}
                      id="mesh-voxel-size"
                      max="10"
                      min="0.001"
                      onChange={(e) =>
                        setMeshOptions((curr) => ({
                          ...curr,
                          downsample_voxel_size: e.target.value,
                        }))
                      }
                      placeholder="Off"
                      step="0.01"
                      type="number"
                      value={meshOptions.downsample_voxel_size}
                    />
                  </label>
                </div>
                <div className="ws-export-row" style={{ marginTop: 6 }}>
                  <button
                    className="ws-subtle-button"
                    disabled={isSubmitting}
                    onClick={handleGenerateSurfaceMesh}
                    type="button"
                  >
                    Filter Cloud &amp; Generate Surface Mesh
                  </button>
                </div>
              </div>
            )}

          {reconstruction.stages?.length > 0 && (
            <div className="ws-subblock">
              <strong>Processing Stages</strong>
              <ul className="ws-limitations-list">
                {reconstruction.stages.map((st, idx) => (
                  <li key={`stage-${idx}`}>
                    <strong>{st.stage}</strong>: {st.status}
                    {st.exit_code !== null && st.exit_code !== undefined ? ` (exit ${st.exit_code})` : ''}
                    {st.duration_seconds !== null && st.duration_seconds !== undefined
                      ? ` · ${st.duration_seconds}s`
                      : ''}
                    {st.error ? ` — ${st.error}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {reconstruction.point_cloud_report && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Point Cloud Processing</strong>
                <span className="ws-provenance-tag ws-provenance-tag--calculated">filtered</span>
              </div>
              <dl className="ws-analysis-fields">
                <div>
                  <dt>Raw / Valid Points</dt>
                  <dd>
                    {reconstruction.point_cloud_report.raw_point_count} raw ·{' '}
                    {reconstruction.point_cloud_report.valid_point_count} valid
                  </dd>
                </div>
                <div>
                  <dt>Removed Invalid / Outliers</dt>
                  <dd>
                    {reconstruction.point_cloud_report.removed_invalid_points} invalid ·{' '}
                    {reconstruction.point_cloud_report.removed_outlier_points} outliers
                  </dd>
                </div>
                <div>
                  <dt>Final Point Count</dt>
                  <dd>{reconstruction.point_cloud_report.downsampled_point_count}</dd>
                </div>
                <div>
                  <dt>Filter Method</dt>
                  <dd>{reconstruction.point_cloud_report.filter_method}</dd>
                </div>
              </dl>
            </div>
          )}

          {reconstruction.surface_mesh_report && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Surface Mesh Validation</strong>
                <span className="ws-provenance-tag ws-provenance-tag--calculated">
                  {reconstruction.surface_mesh_report.succeeded
                    ? reconstruction.surface_mesh_report.is_watertight
                      ? 'watertight'
                      : 'open_shell'
                    : 'failed'}
                </span>
              </div>
              <dl className="ws-analysis-fields">
                <div>
                  <dt>Meshing Method</dt>
                  <dd>{reconstruction.surface_mesh_report.method}</dd>
                </div>
                {reconstruction.surface_mesh_report.succeeded ? (
                  <>
                    <div>
                      <dt>Topology</dt>
                      <dd>
                        {reconstruction.surface_mesh_report.connected_components ?? '—'} component(s) ·{' '}
                        {reconstruction.surface_mesh_report.valid_normals ? 'normals OK' : 'invalid normals'} ·{' '}
                        {reconstruction.surface_mesh_report.consistent_winding
                          ? 'winding consistent'
                          : 'inconsistent winding'}
                      </dd>
                    </div>
                    <div>
                      <dt>Watertight / Volume</dt>
                      <dd>
                        {reconstruction.surface_mesh_report.is_watertight ? 'Yes' : 'No (open shell)'} ·{' '}
                        {reconstruction.surface_mesh_report.is_valid_volume ? 'Valid volume' : 'Not closed volume'}
                      </dd>
                    </div>
                    <div>
                      <dt>Mesh Timing</dt>
                      <dd>{reconstruction.surface_mesh_report.processing_time_seconds ?? '—'}s</dd>
                    </div>
                  </>
                ) : (
                  <div>
                    <dt>Failure Reason</dt>
                    <dd>{reconstruction.surface_mesh_report.failure_reason || 'Meshing failed'}</dd>
                  </div>
                )}
              </dl>
            </div>
          )}

          {reconstruction.mode !== 'local_ply_preview' && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Scale Calibration (Physical Reference)</strong>
                <span className="ws-provenance-tag ws-provenance-tag--user_provided">
                  {reconstruction.scale_calibration_status === 'calibrated'
                    ? 'user_provided'
                    : 'uncalibrated'}
                </span>
              </div>
              <p className="ws-muted-note">
                {reconstruction.scale_calibration_status === 'calibrated' &&
                reconstruction.scale_calibration_record
                  ? `Calibrated (${reconstruction.scale_calibration_record.reference_value} ${reconstruction.scale_calibration_record.reference_units} on ${reconstruction.scale_calibration_record.reference_axis}; scale factor ${reconstruction.scale_calibration_record.scale_factor}). Source artifacts remain unmodified.`
                  : 'Geometry is currently in uncalibrated arbitrary_model_units. Enter a known reference length along a supported axis to calibrate.'}
              </p>
              <div className="ws-context-fields" style={{ marginTop: 6 }}>
                <label className="ws-field-row" htmlFor="cal-ref-len">
                  <span>Reference Length</span>
                  <input
                    disabled={isSubmitting}
                    id="cal-ref-len"
                    max="100000"
                    min="0.001"
                    onChange={(e) =>
                      setCalibrationInput((curr) => ({ ...curr, reference_length: e.target.value }))
                    }
                    step="0.5"
                    type="number"
                    value={calibrationInput.reference_length}
                  />
                </label>
                <label className="ws-field-row" htmlFor="cal-units">
                  <span>Units</span>
                  <select
                    disabled={isSubmitting}
                    id="cal-units"
                    onChange={(e) =>
                      setCalibrationInput((curr) => ({ ...curr, units: e.target.value }))
                    }
                    value={calibrationInput.units}
                  >
                    <option value="millimeters">millimeters</option>
                    <option value="meters">meters</option>
                  </select>
                </label>
                <label className="ws-field-row" htmlFor="cal-axis">
                  <span>Reference Axis</span>
                  <select
                    disabled={isSubmitting}
                    id="cal-axis"
                    onChange={(e) =>
                      setCalibrationInput((curr) => ({ ...curr, axis: e.target.value }))
                    }
                    value={calibrationInput.axis}
                  >
                    <option value="bbox_max_extent">Max BBox Extent</option>
                    <option value="bbox_x">X Extent</option>
                    <option value="bbox_y">Y Extent</option>
                    <option value="bbox_z">Z Extent</option>
                  </select>
                </label>
              </div>
              <div className="ws-export-row" style={{ marginTop: 6 }}>
                <button
                  className="ws-subtle-button"
                  disabled={isSubmitting}
                  onClick={handleApplyScaleCalibration}
                  type="button"
                >
                  Apply Scale Calibration
                </button>
              </div>
            </div>
          )}

          {reconstruction.quality_report && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Reconstruction Quality &amp; Telemetry</strong>
                <span className="ws-provenance-tag ws-provenance-tag--calculated">
                  {reconstruction.quality_report.is_real_photogrammetry
                    ? 'real_photogrammetry'
                    : reconstruction.quality_report.data_origin}
                </span>
              </div>
              <dl className="ws-analysis-fields">
                <div>
                  <dt>Origin Classification</dt>
                  <dd>{formatDataOriginLabel(reconstruction.quality_report, reconstruction)}</dd>
                </div>
                <div>
                  <dt>Input / Registered Images</dt>
                  <dd>
                    {reconstruction.quality_report.input_image_count} input ·{' '}
                    {reconstruction.quality_report.registered_image_count ?? '—'} registered
                  </dd>
                </div>
                <div>
                  <dt>Sparse / Dense Points</dt>
                  <dd>
                    {reconstruction.quality_report.sparse_point_count ?? '—'} sparse ·{' '}
                    {reconstruction.quality_report.dense_point_count ?? '—'} dense
                  </dd>
                </div>
                <div>
                  <dt>Surface Mesh Topology</dt>
                  <dd>
                    {reconstruction.quality_report.surface_mesh_vertex_count ?? '—'} verts ·{' '}
                    {reconstruction.quality_report.surface_mesh_face_count ?? '—'} faces ·{' '}
                    {reconstruction.quality_report.connected_components ?? '—'} comp. ·{' '}
                    {reconstruction.quality_report.watertight === null
                      ? '—'
                      : reconstruction.quality_report.watertight
                        ? 'Watertight'
                        : 'Open shell'}
                  </dd>
                </div>
                <div>
                  <dt>Scale Calibration</dt>
                  <dd>
                    {reconstruction.quality_report.scale_calibrated
                      ? `Calibrated (${activeGeo.model_units})`
                      : 'Uncalibrated (arbitrary_model_units)'}
                  </dd>
                </div>
              </dl>
              {reconstruction.quality_report.warnings?.length > 0 && (
                <ul className="ws-limitations-list" style={{ marginTop: 6 }}>
                  {reconstruction.quality_report.warnings.map((w, idx) => (
                    <li key={`qwarn-${idx}`}>{w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {activeGeo.measured_values?.length > 0 && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Scale Reference</strong>
                <span className="ws-provenance-tag ws-provenance-tag--user_provided">
                  {activeGeo.measured_values[0].provenance}
                </span>
              </div>
              <ul className="ws-analysis-list">
                {activeGeo.measured_values.map((entry, idx) => (
                  <li key={`meas-${idx}`}>
                    <strong>
                      {entry.name}: {entry.value} ({entry.units})
                    </strong>
                    {entry.note && <p className="ws-muted-note">{entry.note}</p>}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {activeGeo.estimated_values?.length > 0 && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Estimated Values</strong>
                <span className="ws-provenance-tag ws-provenance-tag--estimated">estimated</span>
              </div>
              <ul className="ws-analysis-list">
                {activeGeo.estimated_values.map((entry, idx) => (
                  <li key={`est-${idx}`}>
                    <strong>
                      {entry.name}: {entry.value}
                    </strong>
                    {entry.note && <p className="ws-muted-note">{entry.note}</p>}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {activeGeo.assumed_values?.length > 0 && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Assumed Values</strong>
                <span className="ws-provenance-tag ws-provenance-tag--user_provided">assumed</span>
              </div>
              <ul className="ws-analysis-list">
                {activeGeo.assumed_values.map((entry, idx) => (
                  <li key={`assump-${idx}`}>
                    <strong>
                      {entry.name}: {entry.value} ({entry.units})
                    </strong>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {reconstruction.known_limitations?.length > 0 && (
            <div className="ws-subblock">
              <h5>Limitations</h5>
              <ul className="ws-limitations-list">
                {reconstruction.known_limitations.map((item, idx) => (
                  <li key={`recon-lim-${idx}`}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="ws-safety-flags">
            <StatusBadge tone="unsaved">Not parametric CAD</StatusBadge>
            <StatusBadge tone="unsaved">Not manufacturing-ready</StatusBadge>
          </div>

          {(reconstruction.available_formats?.length > 0 ||
            reconstruction.intermediate_artifacts_retained) && (
            <div className="ws-export-row">
              {reconstruction.status === 'completed' &&
                reconstruction.mode === 'single_image_approx' &&
                reconstruction.editable_assumptions?.profile_type === 'l_bracket' && (
                  <>
                  <button
                    className="ws-subtle-button"
                    disabled={isSubmitting}
                    onClick={handleDownloadCadSource}
                    type="button"
                  >
                    <Download aria-hidden="true" size={13} />
                    Download OpenSCAD Concept
                  </button>
                  <button
                    className="ws-subtle-button"
                    disabled={isSubmitting}
                    onClick={handleOpenCadSource}
                    type="button"
                  >
                    Open in Code Editor
                  </button>
                  </>
                )}
              {reconstruction.available_formats?.map((fmt) => (
                <a
                  className="ws-subtle-button"
                  download={`rivivo_${reconstruction.reconstruction_id.slice(0, 8)}.${fmt}`}
                  href={getApiUrl(
                    `/api/reconstructions/${reconstruction.reconstruction_id}/model?format=${fmt}`,
                  )}
                  key={fmt}
                >
                  <Download aria-hidden="true" size={13} />
                  Export {fmt.toUpperCase()}
                </a>
              ))}
              {reconstruction.intermediate_artifacts_retained && (
                <button
                  className="ws-subtle-button"
                  disabled={isSubmitting}
                  onClick={handleCleanupIntermediates}
                  type="button"
                >
                  <Trash2 aria-hidden="true" size={13} />
                  Clean Intermediates
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
