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
  createPlyTestFixture,
  createReconstruction,
  getApiUrl,
  getReconstructionCapabilities,
  getReconstructionGeometry,
  getReconstructionStatus,
  updateReconstructionAssumptions,
} from '../../services/api'
import StatusBadge from '../common/StatusBadge'

const IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png'])
const ALLOWED_MIME_TYPES = new Set(['image/jpeg', 'image/png'])
const MAX_FILE_SIZE = 10 * 1024 * 1024

function getExtension(fileName) {
  return fileName.split('.').pop()?.toLowerCase() ?? ''
}

function validateImageFile(file) {
  const ext = getExtension(file.name)
  if (!IMAGE_EXTENSIONS.has(ext)) {
    return `${file.name}: Unsupported extension. Only JPG, JPEG, and PNG images are accepted.`
  }
  if (file.type && !ALLOWED_MIME_TYPES.has(file.type.toLowerCase())) {
    return `${file.name}: Unsupported MIME type. Upload a valid JPEG or PNG file.`
  }
  if (file.size === 0) {
    return `${file.name}: Image file is empty.`
  }
  if (file.size > MAX_FILE_SIZE) {
    return `${file.name}: Image exceeds the 10 MB size limit.`
  }
  return ''
}

function formatTuple(values) {
  if (!Array.isArray(values) || values.length !== 3) return '—'
  return values.map((v) => Number(v).toFixed(3)).join(' × ')
}

export default function ReconstructionSection({
  analysisResult = null,
  onNotice,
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
    calibrated_base_length_mm: '',
  })
  const [suggestedFromAnalysis, setSuggestedFromAnalysis] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [geometryDetails, setGeometryDetails] = useState(null)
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
      onNotice?.(`Loaded synthetic ${kind === 'point_cloud' ? 'point-cloud' : 'mesh'} PLY test fixture.`)
    } catch (error) {
      const msg = error?.message || 'Unable to load synthetic PLY fixture.'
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

  function updateAssumptionField(field, value) {
    setAssumptions((current) => ({
      ...current,
      [field]:
        field === 'profile_type'
          ? value
          : field === 'calibrated_base_length_mm'
            ? value
            : Number(value),
    }))
  }

  function buildAssumptionsPayload() {
    const rawCal = String(assumptions.calibrated_base_length_mm ?? '').trim()
    return {
      profile_type: assumptions.profile_type,
      base_length_units: Number(assumptions.base_length_units),
      flange_height_units: Number(assumptions.flange_height_units),
      width_units: Number(assumptions.width_units),
      thickness_units: Number(assumptions.thickness_units),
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
                  ? 'Ordered photo set · COLMAP detected'
                  : 'Ordered photo set · COLMAP unavailable on host'
                : 'Ordered photo set · SfM photogrammetry'}
            </span>
          </div>
        </label>
      </div>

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
        </div>
      )}

      <div className="ws-recon-actions">
        <button
          className="ws-analyze-button"
          disabled={
            isSubmitting ||
            (mode === 'single_image_approx' ? !singleImageFile : multiFiles.length < 2)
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
            disabled={isSubmitting}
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
          {reconstruction.processing_errors?.map((err, idx) => (
            <p key={`recon-err-${idx}`}>{err}</p>
          ))}
        </div>
      )}

      {reconstruction?.status === 'completed' && activeGeo && (
        <div className="ws-result-card" style={{ marginTop: 8 }}>
          <div className="ws-result-card-head">
            <h4>Geometry Metadata</h4>
            <span className="ws-provenance-tag ws-provenance-tag--calculated">
              {activeGeo.scale_calibration_status}
            </span>
          </div>
          <dl className="ws-analysis-fields">
            <div>
              <dt>Method</dt>
              <dd>{reconstruction.reconstruction_method}</dd>
            </div>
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

          {reconstruction.available_formats?.length > 0 && (
            <div className="ws-export-row">
              {reconstruction.available_formats.map((fmt) => (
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
            </div>
          )}
        </div>
      )}
    </section>
  )
}
