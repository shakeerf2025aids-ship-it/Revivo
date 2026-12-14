import { useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCheck2,
  LoaderCircle,
  Plus,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { getApiUrl, validateReconstructionGeometry } from '../../services/api'
import { formatDataOriginLabel } from '../../utils/reconstructionHelpers'
import StatusBadge from '../common/StatusBadge'

function createMeasurementRow() {
  return {
    name: 'Measured reference span',
    axis: 'bbox_max_extent',
    measured_value: '',
    units: 'millimeters',
    tolerance_percent: '5',
  }
}

export default function GeometryValidationSection({
  onNotice,
  onReconstructionChange,
  reconstruction,
}) {
  const [measurements, setMeasurements] = useState([createMeasurementRow()])
  const [targetArtifact, setTargetArtifact] = useState('auto')
  const [isValidating, setIsValidating] = useState(false)
  const [validationError, setValidationError] = useState('')

  const report = reconstruction?.validation_report || null
  const cadReadinessReasons = report
    ? [
        ...(report.is_synthetic_test_fixture ? ['Synthetic fixture, not measured product geometry'] : []),
        ...(report.calibration_status !== 'calibrated' ? ['Physical scale is not calibrated'] : []),
        ...((report.checks || [])
          .filter((check) =>
            [
              'vertices_validity',
              'faces_validity',
              'degenerate_triangles',
              'duplicate_geometry',
              'normals_and_winding',
              'connected_components',
              'watertight_and_volume',
              'self_intersections',
              'bounding_box_and_units',
            ].includes(check.check_id) && check.status !== 'passed',
          )
          .map((check) => `${check.name}: ${check.status.replaceAll('_', ' ')}`)),
        ...((report.dimensional_comparisons || [])
          .filter((comparison) => comparison.status === 'deviation_exceeds_tolerance')
          .map((comparison) => `${comparison.name}: measured deviation exceeds tolerance`)),
      ]
    : []
  const canValidate =
    Boolean(reconstruction?.reconstruction_id) &&
    reconstruction?.status === 'completed' &&
    reconstruction?.mode !== 'local_ply_preview'

  function updateRow(index, field, value) {
    setMeasurements((current) =>
      current.map((row, idx) => (idx === index ? { ...row, [field]: value } : row)),
    )
  }

  function addRow() {
    setMeasurements((current) => [...current, createMeasurementRow()])
  }

  function removeRow(index) {
    setMeasurements((current) => current.filter((_, idx) => idx !== index))
  }

  async function handleRunValidation() {
    if (!canValidate || !reconstruction?.reconstruction_id) return
    setValidationError('')

    const preparedMeasurements = []
    for (const row of measurements) {
      const rawVal = String(row.measured_value ?? '').trim()
      if (!rawVal) continue
      const numeric = Number(rawVal)
      const tol = Number(row.tolerance_percent) || 5.0
      if (!Number.isFinite(numeric) || numeric <= 0) {
        setValidationError(`Measurement '${row.name || 'Reference'}' must be greater than 0.`)
        return
      }
      if (!Number.isFinite(tol) || tol <= 0 || tol > 100) {
        setValidationError('Tolerance percent must be between 0 and 100.')
        return
      }
      preparedMeasurements.push({
        name: row.name.trim() || 'Measured reference dimension',
        axis: row.axis,
        measured_value: numeric,
        units: row.units,
        tolerance_percent: tol,
      })
    }

    const chosenArtifact =
      targetArtifact !== 'auto'
        ? targetArtifact
        : reconstruction.selected_artifact?.artifact_kind || null

    setIsValidating(true)
    try {
      const updated = await validateReconstructionGeometry(reconstruction.reconstruction_id, {
        artifact_kind: chosenArtifact,
        measurements: preparedMeasurements,
      })
      onReconstructionChange({
        ...updated,
        selected_artifact: reconstruction.selected_artifact || null,
      })
      const statusText = updated.validation_report?.overall_status || 'completed'
      onNotice?.(`Geometry validation finished (${statusText.replaceAll('_', ' ')}).`)
    } catch (error) {
      const msg = error?.message || 'Unable to run engineering geometry validation.'
      setValidationError(msg)
      onNotice?.(msg)
    } finally {
      setIsValidating(false)
    }
  }

  const badgeTone = !report
    ? 'pending'
    : report.overall_status === 'passed'
      ? 'saved'
      : 'unsaved'

  const statusLabel = !report
    ? 'Not validated'
    : report.overall_status === 'passed'
      ? 'Passed'
      : report.overall_status === 'passed_with_warnings'
        ? 'Warnings'
        : report.overall_status === 'incomplete'
          ? 'Incomplete'
          : 'Failed'

  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">3b.</span>
        <h3>Engineering Geometry Validation</h3>
        <StatusBadge tone={badgeTone}>{statusLabel}</StatusBadge>
      </div>

      <p className="ws-muted-note">
        Evaluates discrete geometry checks and compares independent reference measurements before any CAD or redesign stage. Source artifacts are never modified.
      </p>

      {reconstruction?.artifacts?.length > 0 && (
        <div className="ws-context-fields" style={{ marginTop: 6 }}>
          <label className="ws-field-row" htmlFor="val-target-artifact">
            <span>Validation Artifact</span>
            <select
              disabled={isValidating}
              id="val-target-artifact"
              onChange={(e) => setTargetArtifact(e.target.value)}
              value={targetArtifact}
            >
              <option value="auto">
                Active / Best ({reconstruction.selected_artifact?.artifact_kind || 'auto'})
              </option>
              {reconstruction.artifacts.map((art) => (
                <option key={`val-opt-${art.artifact_kind}`} value={art.artifact_kind}>
                  {art.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      <div className="ws-subblock" style={{ marginTop: 8 }}>
        <div className="ws-subblock-head">
          <strong>Independent Reference Measurements (Optional)</strong>
          <button
            className="ws-subtle-button"
            disabled={isValidating}
            onClick={addRow}
            type="button"
          >
            <Plus aria-hidden="true" size={12} />
            Add Measurement
          </button>
        </div>

        {measurements.map((row, idx) => (
          <div className="ws-context-fields" key={`meas-row-${idx}`} style={{ marginTop: 6 }}>
            <label className="ws-field-row" htmlFor={`val-name-${idx}`}>
              <span>Label</span>
              <input
                disabled={isValidating}
                id={`val-name-${idx}`}
                onChange={(e) => updateRow(idx, 'name', e.target.value)}
                placeholder="e.g. Base length (caliper)"
                type="text"
                value={row.name}
              />
            </label>
            <label className="ws-field-row" htmlFor={`val-axis-${idx}`}>
              <span>Axis</span>
              <select
                disabled={isValidating}
                id={`val-axis-${idx}`}
                onChange={(e) => updateRow(idx, 'axis', e.target.value)}
                value={row.axis}
              >
                <option value="bbox_max_extent">Max BBox Extent</option>
                <option value="bbox_x">X Extent</option>
                <option value="bbox_y">Y Extent</option>
                <option value="bbox_z">Z Extent</option>
              </select>
            </label>
            <label className="ws-field-row" htmlFor={`val-value-${idx}`}>
              <span>Measured Value</span>
              <input
                disabled={isValidating}
                id={`val-value-${idx}`}
                min="0.001"
                onChange={(e) => updateRow(idx, 'measured_value', e.target.value)}
                placeholder="Optional"
                step="0.1"
                type="number"
                value={row.measured_value}
              />
            </label>
            <label className="ws-field-row" htmlFor={`val-units-${idx}`}>
              <span>Units / Tol (%)</span>
              <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                <select
                  aria-label={`Measurement ${idx + 1} units`}
                  disabled={isValidating}
                  id={`val-units-${idx}`}
                  onChange={(e) => updateRow(idx, 'units', e.target.value)}
                  value={row.units}
                >
                  <option value="millimeters">mm</option>
                  <option value="meters">m</option>
                </select>
                <input
                  aria-label={`Measurement ${idx + 1} tolerance percent`}
                  disabled={isValidating}
                  max="100"
                  min="0.1"
                  onChange={(e) => updateRow(idx, 'tolerance_percent', e.target.value)}
                  step="0.5"
                  style={{ width: 58 }}
                  type="number"
                  value={row.tolerance_percent}
                />
                {measurements.length > 1 && (
                  <button
                    aria-label={`Remove measurement ${idx + 1}`}
                    className="ws-icon-button"
                    disabled={isValidating}
                    onClick={() => removeRow(idx)}
                    type="button"
                  >
                    <Trash2 size={12} />
                  </button>
                )}
              </div>
            </label>
          </div>
        ))}
      </div>

      <div className="ws-recon-actions" style={{ marginTop: 8 }}>
        <button
          className="ws-analyze-button"
          disabled={!canValidate || isValidating}
          onClick={handleRunValidation}
          type="button"
        >
          {isValidating ? (
            <>
              <LoaderCircle aria-hidden="true" className="ws-spin" size={15} />
              Validating Geometry…
            </>
          ) : (
            <>
              <ShieldCheck aria-hidden="true" size={15} />
              Run Geometry Validation
            </>
          )}
        </button>
      </div>

      {validationError && (
        <div className="ws-analysis-error" role="alert" style={{ marginTop: 8 }}>
          <div className="ws-analysis-error-head">
            <AlertTriangle aria-hidden="true" size={15} />
            <strong>Validation Error</strong>
          </div>
          <p>{validationError}</p>
        </div>
      )}

      {report && (
        <div className="ws-result-card" style={{ marginTop: 8 }}>
          <div className="ws-result-card-head">
            <h4>Validation Summary</h4>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <span
                className={`ws-provenance-tag ${
                  report.is_synthetic_test_fixture
                    ? 'ws-provenance-tag--estimated'
                    : 'ws-provenance-tag--calculated'
                }`}
              >
                {formatDataOriginLabel(report, reconstruction)}
              </span>
              <span className="ws-provenance-tag ws-provenance-tag--calculated">
                {report.overall_status}
              </span>
            </div>
          </div>

          <dl className="ws-analysis-fields">
            <div>
              <dt>Validated Artifact</dt>
              <dd>{report.artifact_kind}</dd>
            </div>
            <div>
              <dt>Calibration Status</dt>
              <dd>
                {report.calibration_status} ({report.model_units})
              </dd>
            </div>
            <div>
              <dt>Ready for CAD Stage</dt>
              <dd>
                {report.ready_for_cad_stage
                  ? 'Yes, required geometry checks passed'
                  : 'No, one or more required conditions are not satisfied'}
              </dd>
            </div>
            {report.geometry_stats && (
              <div>
                <dt>Geometry Counts</dt>
                <dd>
                  {report.geometry_stats.vertex_count} verts · {report.geometry_stats.face_count} faces ·{' '}
                  {report.geometry_stats.degenerate_face_count} degen ·{' '}
                  {report.geometry_stats.duplicate_face_count} dup faces
                </dd>
              </div>
            )}
          </dl>

          {!report.ready_for_cad_stage && (
            <div className="ws-subblock" role="status">
              <div className="ws-subblock-head">
                <strong>CAD Readiness Blockers</strong>
                <AlertTriangle aria-hidden="true" size={14} />
              </div>
              {cadReadinessReasons.length > 0 ? (
                <ul className="ws-limitations-list">
                  {cadReadinessReasons.map((reason, idx) => (
                    <li key={`cad-blocker-${idx}`}>{reason}</li>
                  ))}
                </ul>
              ) : (
                <p className="ws-muted-note">
                  Review the individual checks and warnings. A skipped or inconclusive check does not qualify as passed.
                </p>
              )}
            </div>
          )}

          <div className="ws-subblock">
            <div className="ws-subblock-head">
              <strong>Individual Geometry Checks</strong>
              <FileCheck2 aria-hidden="true" size={14} />
            </div>
            <ul className="ws-analysis-list">
              {report.checks.map((chk) => (
                <li key={chk.check_id}>
                  <div className="ws-analysis-list-head">
                    <strong>{chk.name}</strong>
                    <span
                      className={`ws-provenance-tag ${
                        chk.status === 'passed'
                          ? 'ws-provenance-tag--calculated'
                          : chk.status === 'failed'
                            ? 'ws-provenance-tag--user_provided'
                            : 'ws-provenance-tag--estimated'
                      }`}
                    >
                      {chk.status}
                    </span>
                  </div>
                  <p className="ws-muted-note">{chk.details}</p>
                </li>
              ))}
            </ul>
          </div>

          {report.dimensional_comparisons?.length > 0 && (
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Dimensional Comparison</strong>
                <span className="ws-provenance-tag ws-provenance-tag--measured">measured vs model</span>
              </div>
              <ul className="ws-analysis-list">
                {report.dimensional_comparisons.map((cmp, idx) => (
                  <li key={`cmp-${idx}`}>
                    <div className="ws-analysis-list-head">
                      <strong>
                        {cmp.name} ({cmp.axis})
                      </strong>
                      <span className="ws-provenance-tag ws-provenance-tag--calculated">
                        {cmp.status}
                      </span>
                    </div>
                    <p className="ws-muted-note">
                      Model: {cmp.model_value} {cmp.model_units} [{cmp.model_value_provenance}] ·
                      Measured: {cmp.measured_value} {cmp.measured_units} [{cmp.measured_provenance}]
                    </p>
                    <p className="ws-muted-note">
                      {cmp.absolute_deviation !== null && cmp.percentage_deviation !== null
                        ? `Deviation: ${cmp.absolute_deviation} ${cmp.measured_units} (${cmp.percentage_deviation}%) [${cmp.deviation_provenance}]`
                        : cmp.note}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {report.warnings?.length > 0 && (
            <div className="ws-subblock">
              <h5>Validation Warnings</h5>
              <ul className="ws-limitations-list">
                {report.warnings.map((w, idx) => (
                  <li key={`val-warn-${idx}`}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {report.unverified_properties?.length > 0 && (
            <div className="ws-subblock">
              <h5>Unverified Properties</h5>
              <ul className="ws-limitations-list">
                {report.unverified_properties.map((u, idx) => (
                  <li key={`val-unv-${idx}`}>{u}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="ws-safety-flags">
            <StatusBadge tone="unsaved">Not manufacturing-ready</StatusBadge>
            <StatusBadge tone="unsaved">Structural safety unverified</StatusBadge>
          </div>

          <div className="ws-export-row">
            <a
              className="ws-subtle-button"
              download={`rivivo_validation_${reconstruction.reconstruction_id.slice(0, 8)}.pdf`}
              href={getApiUrl(
                `/api/reconstructions/${reconstruction.reconstruction_id}/validation-report.pdf`,
              )}
            >
              <Download aria-hidden="true" size={13} />
              Download Validation PDF
            </a>
            <a
              className="ws-subtle-button"
              download={`rivivo_validation_${reconstruction.reconstruction_id.slice(0, 8)}.json`}
              href={getApiUrl(
                `/api/reconstructions/${reconstruction.reconstruction_id}/validation-report?download=true`,
              )}
            >
              <CheckCircle2 aria-hidden="true" size={13} />
              Download Validation JSON
            </a>
          </div>
        </div>
      )}
    </section>
  )
}
