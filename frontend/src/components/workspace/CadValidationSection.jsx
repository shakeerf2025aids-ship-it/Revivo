import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Layers3,
  LoaderCircle,
  Play,
} from 'lucide-react'
import {
  downloadParameterizedCadSource,
  downloadRenderedCadStl,
  getReconstructionCapabilities,
  renderParameterizedCadStl,
} from '../../services/api'
import {
  deriveCadValidationUiState,
  formatTuple,
  getCadBadgeTone,
} from '../../utils/reconstructionHelpers'
import StatusBadge from '../common/StatusBadge'

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function CadValidationSection({
  onNotice,
  onReconstructionChange,
  reconstruction,
}) {
  const [capabilities, setCapabilities] = useState(reconstruction?.capabilities || null)
  const [toleranceInput, setToleranceInput] = useState('0.05')
  const [applyCalibration, setApplyCalibration] = useState(true)
  const [isRendering, setIsRendering] = useState(false)
  const [isDownloading, setIsDownloading] = useState(false)
  const [cadError, setCadError] = useState('')

  useEffect(() => {
    if (reconstruction?.capabilities) {
      setCapabilities(reconstruction.capabilities)
      return undefined
    }
    let cancelled = false
    getReconstructionCapabilities()
      .then((caps) => {
        if (!cancelled) setCapabilities(caps)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [reconstruction?.capabilities])

  const uiState = deriveCadValidationUiState({ reconstruction, capabilities })
  const report = uiState.report
  const hasCalibration = Boolean(
    reconstruction?.editable_assumptions?.calibrated_base_length_mm,
  )

  async function handleRenderAndValidate() {
    if (!uiState.isEligibleConcept || !reconstruction?.reconstruction_id) return
    const tolerance = Number(toleranceInput)
    if (!Number.isFinite(tolerance) || tolerance <= 0 || tolerance > 50) {
      setCadError('Enter a valid positive tolerance (between 0.0001 and 50).')
      return
    }

    setCadError('')
    setIsRendering(true)
    try {
      const updated = await renderParameterizedCadStl(reconstruction.reconstruction_id, {
        applyCalibration: hasCalibration ? applyCalibration : false,
        dimensionTolerance: tolerance,
      })
      onReconstructionChange(updated)
      const statusText = updated?.cad_report?.geometry_validation_status || 'updated'
      onNotice?.(`OpenSCAD CAD render & geometry validation status: ${statusText}.`)
    } catch (error) {
      const message = error?.message || 'OpenSCAD CAD rendering failed.'
      setCadError(message)
      onNotice?.(message)
    } finally {
      setIsRendering(false)
    }
  }

  async function handleDownloadScad() {
    if (!uiState.canDownloadScad || !reconstruction?.reconstruction_id) return
    setCadError('')
    setIsDownloading(true)
    try {
      const blob = await downloadParameterizedCadSource(reconstruction.reconstruction_id)
      triggerBlobDownload(
        blob,
        `revivo_bracket_${reconstruction.reconstruction_id.slice(0, 8)}.scad`,
      )
      onNotice?.('Downloaded OpenSCAD source (.scad).')
    } catch (error) {
      const message = error?.message || 'Unable to download OpenSCAD source.'
      setCadError(message)
      onNotice?.(message)
    } finally {
      setIsDownloading(false)
    }
  }

  async function handleDownloadStl() {
    if (!uiState.canDownloadStl || !reconstruction?.reconstruction_id) return
    setCadError('')
    setIsDownloading(true)
    try {
      const blob = await downloadRenderedCadStl(reconstruction.reconstruction_id)
      triggerBlobDownload(
        blob,
        `revivo_bracket_${reconstruction.reconstruction_id.slice(0, 8)}.stl`,
      )
      onNotice?.('Downloaded OpenSCAD-rendered STL geometry.')
    } catch (error) {
      const message = error?.message || 'Unable to download rendered STL.'
      setCadError(message)
      onNotice?.(message)
    } finally {
      setIsDownloading(false)
    }
  }

  return (
    <section
      aria-label="CAD Generation and OpenSCAD Validation"
      className="ws-assistant-section ws-cad-status-section"
    >
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">6.</span>
        <h3>CAD Generation &amp; Validation</h3>
        <Layers3 aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>

      <div className="ws-cad-status-list">
        <div className="ws-cad-status-row">
          <span>OpenSCAD availability</span>
          <StatusBadge tone={getCadBadgeTone(uiState.openscadStatusLabel)}>
            {uiState.openscadStatusLabel}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>Rendering status</span>
          <StatusBadge tone={getCadBadgeTone(uiState.renderingStatus)}>
            {uiState.renderingStatus}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>STL export status</span>
          <StatusBadge tone={getCadBadgeTone(uiState.stlExportStatus)}>
            {uiState.stlExportStatus}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>Geometry validation</span>
          <StatusBadge tone={getCadBadgeTone(uiState.geometryValidationStatus)}>
            {uiState.geometryValidationStatus}
          </StatusBadge>
        </div>
      </div>

      {uiState.openscadVersion && (
        <p className="ws-muted-note" style={{ marginTop: 6 }}>
          Detected CLI: <code>{uiState.openscadVersion}</code>
        </p>
      )}

      {!uiState.openscadAvailable && (
        <div className="ws-subblock" role="note" style={{ marginTop: 8 }}>
          <div className="ws-subblock-head">
            <strong>OpenSCAD Unavailable</strong>
            <AlertTriangle aria-hidden="true" size={14} />
          </div>
          <p className="ws-muted-note">
            {uiState.openscadInstallHint ||
              'OpenSCAD CLI is unavailable on this host. Install OpenSCAD to render and validate STL output.'}
          </p>
        </div>
      )}

      {uiState.isEligibleConcept ? (
        <div className="ws-subblock" style={{ marginTop: 8 }}>
          <div className="ws-assumptions-grid">
            <label className="ws-field-row" htmlFor="cad-tolerance-input">
              <span>Dim. tolerance ({hasCalibration && applyCalibration ? 'mm' : 'units'})</span>
              <input
                disabled={isRendering}
                id="cad-tolerance-input"
                max="50"
                min="0.001"
                onChange={(e) => setToleranceInput(e.target.value)}
                step="0.01"
                type="number"
                value={toleranceInput}
              />
            </label>
          </div>

          {hasCalibration && (
            <label className="ws-checkbox-row" style={{ marginTop: 6 }}>
              <input
                checked={applyCalibration}
                disabled={isRendering}
                onChange={(e) => setApplyCalibration(e.target.checked)}
                type="checkbox"
              />
              <span>Scale OpenSCAD output to calibrated mm</span>
            </label>
          )}

          <div className="ws-recon-actions" style={{ marginTop: 8 }}>
            <button
              className="ws-analyze-button"
              disabled={isRendering || !uiState.openscadAvailable}
              onClick={handleRenderAndValidate}
              type="button"
            >
              {isRendering ? (
                <>
                  <LoaderCircle aria-hidden="true" className="ws-spin" size={14} />
                  Rendering OpenSCAD STL…
                </>
              ) : (
                <>
                  <Play aria-hidden="true" size={14} />
                  Render &amp; Validate STL
                </>
              )}
            </button>
          </div>

          <div className="ws-export-row" style={{ marginTop: 8 }}>
            <button
              className="ws-subtle-button"
              disabled={!uiState.canDownloadScad || isDownloading}
              onClick={handleDownloadScad}
              type="button"
            >
              <Download aria-hidden="true" size={13} />
              Download SCAD
            </button>
            <button
              className="ws-subtle-button"
              disabled={!uiState.canDownloadStl || isDownloading}
              onClick={handleDownloadStl}
              type="button"
            >
              <Download aria-hidden="true" size={13} />
              Download STL
            </button>
          </div>
        </div>
      ) : (
        <p className="ws-muted-note" style={{ marginTop: 8 }}>
          Run a single-image L-bracket reconstruction to enable parametric OpenSCAD export and STL
          rendering validation.
        </p>
      )}

      {cadError && (
        <p className="ws-validation-error" role="alert" style={{ marginTop: 8 }}>
          {cadError}
        </p>
      )}

      {report && (
        <div className="ws-subblock" style={{ marginTop: 10 }}>
          <div className="ws-subblock-head">
            <strong>STL Validation Report ({report.units})</strong>
            <CheckCircle2 aria-hidden="true" size={14} />
          </div>

          <div className="ws-cad-status-list">
            <div className="ws-cad-status-row">
              <span>Expected Bounding Box</span>
              <strong>{formatTuple(report.expected_bounding_box)}</strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Actual Bounding Box</span>
              <strong>{formatTuple(report.actual_bounding_box)}</strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Vertices / Faces</span>
              <strong>
                {report.vertex_count ?? '—'} / {report.face_count ?? '—'}
              </strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Watertight / Components</span>
              <strong>
                {report.watertight === null || report.watertight === undefined
                  ? '—'
                  : `${report.watertight ? 'Yes' : 'No'} / ${report.connected_components ?? '—'}`}
              </strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Volume / Surface Area</span>
              <strong>
                {report.volume !== null && report.volume !== undefined
                  ? `${report.volume.toFixed(3)} / ${(report.surface_area ?? 0).toFixed(3)}`
                  : '—'}
              </strong>
            </div>
            <div className="ws-cad-status-row">
              <span>Normals / Degenerate</span>
              <strong>
                {report.normals_consistent === null || report.normals_consistent === undefined
                  ? '—'
                  : `${report.normals_consistent ? 'Consistent' : 'Mixed'} / ${
                      report.degenerate_face_count ?? 0
                    }`}
              </strong>
            </div>
          </div>

          {report.dimension_deviations?.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <h5>Dimension Deviations (Tolerance ±{report.dimension_tolerance})</h5>
              <ul className="ws-analysis-list">
                {report.dimension_deviations.map((dev) => (
                  <li key={dev.axis}>
                    <div className="ws-analysis-list-head">
                      <strong>{dev.axis}</strong>
                      <StatusBadge tone={dev.within_tolerance ? 'saved' : 'failed'}>
                        {dev.within_tolerance ? 'PASS' : 'FAILED'}
                      </StatusBadge>
                    </div>
                    <p className="ws-muted-note">
                      Expected: {dev.expected_value} · Actual: {dev.actual_value} · Δ{' '}
                      {dev.absolute_deviation} ({dev.percentage_deviation}%)
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {report.hole_measurements?.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <h5>
                Hole Checks (Measured Euler Genus: {report.measured_hole_genus ?? '—'})
              </h5>
              <ul className="ws-analysis-list">
                {report.hole_measurements.map((hole) => (
                  <li key={hole.hole_name}>
                    <div className="ws-analysis-list-head">
                      <strong>{hole.hole_name}</strong>
                      <StatusBadge tone={hole.within_tolerance ? 'saved' : 'unsaved'}>
                        {hole.clear_through ? 'Clear' : 'Blocked'}
                      </StatusBadge>
                    </div>
                    <p className="ws-muted-note">
                      Expected Ø {hole.expected_diameter} · Measured Span:{' '}
                      {hole.measured_diameter !== null && hole.measured_diameter !== undefined
                        ? hole.measured_diameter
                        : 'Not measured'}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {report.warnings?.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <h5>Validation Warnings</h5>
              <ul className="ws-limitations-list">
                {report.warnings.map((warning, index) => (
                  <li key={`cad-warn-${index}`}>{warning}</li>
                ))}
              </ul>
            </div>
          )}

          {report.errors?.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <h5>Rendering / Validation Errors</h5>
              <ul className="ws-limitations-list">
                {report.errors.map((errText, index) => (
                  <li key={`cad-err-${index}`}>{errText}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="ws-safety-flags" style={{ marginTop: 8 }}>
            <StatusBadge tone="unsaved">Not manufacturing-ready</StatusBadge>
            <StatusBadge tone="unsaved">Structural safety unverified</StatusBadge>
          </div>
        </div>
      )}
    </section>
  )
}
