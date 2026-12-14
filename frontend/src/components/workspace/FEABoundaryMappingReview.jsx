import { useCallback, useEffect, useRef, useState } from 'react'
import {
  approveFEABoundaryMapping,
  getFEABoundaryMapping,
  getFEABoundaryMappingHistory,
  saveFEABoundaryMapping,
} from '../../services/api'
import StatusBadge from '../common/StatusBadge'

const EMPTY = {
  loadInterface: '',
  loadType: 'force',
  loadDirectionX: '0',
  loadDirectionY: '-1',
  loadDirectionZ: '0',
  loadMagnitude: '',
  loadUnits: 'N',
  supportInterface: '',
  supportType: 'fixed',
  supportDirectionX: '0',
  supportDirectionY: '1',
  supportDirectionZ: '0',
  approvalNote: '',
}

function isCurrentMapping(mapping, selection, reconstructionId, readiness) {
  return Boolean(
    mapping &&
      selection &&
      readiness?.tetrahedral_mesh_validation_status === 'VALIDATED' &&
      mapping.reconstruction_id === reconstructionId &&
      mapping.region_revision === selection.region_revision &&
      mapping.msh_sha256 === selection.msh_sha256 &&
      mapping.source_stl_sha256 === selection.source_stl_sha256 &&
      mapping.msh_sha256 === readiness.msh_sha256 &&
      mapping.source_stl_sha256 === readiness.source_stl_sha256 &&
      mapping.mesh_identity_current,
  )
}

export default function FEABoundaryMappingReview({
  reconstructionId,
  readiness,
  regionSelection,
}) {
  const [mapping, setMapping] = useState(null)
  const [history, setHistory] = useState([])
  const [form, setForm] = useState(EMPTY)
  const [confirmMappingAccuracy, setConfirmMappingAccuracy] = useState(false)
  const [confirmEngineeringReview, setConfirmEngineeringReview] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const requestIdRef = useRef(0)
  const mutationIdRef = useRef(0)
  const currentIdentityRef = useRef('')
  const identityKey = JSON.stringify([
    reconstructionId || '',
    regionSelection?.region_revision || 0,
    regionSelection?.msh_sha256 || '',
    regionSelection?.source_stl_sha256 || '',
    readiness?.msh_sha256 || '',
    readiness?.source_stl_sha256 || '',
    readiness?.tetrahedral_mesh_validation_status || '',
  ])
  currentIdentityRef.current = identityKey
  const hasCurrentIdentity = Boolean(
    regionSelection?.mesh_identity_current &&
      readiness?.tetrahedral_mesh_validation_status === 'VALIDATED' &&
      regionSelection.msh_sha256 === readiness.msh_sha256 &&
      regionSelection.source_stl_sha256 === readiness.source_stl_sha256,
  )

  const loadReview = useCallback(async () => {
    const requestId = ++requestIdRef.current
    const requestedIdentity = identityKey
    const isCurrent = () =>
      requestIdRef.current === requestId && currentIdentityRef.current === requestedIdentity
    if (!reconstructionId || !hasCurrentIdentity) {
      setMapping(null)
      setHistory([])
      setBusy(false)
      return
    }
    setBusy(true)
    setError('')
    try {
      const [current, audit] = await Promise.allSettled([
        getFEABoundaryMapping(reconstructionId),
        getFEABoundaryMappingHistory(reconstructionId),
      ])
      if (!isCurrent()) return
      if (current.status === 'fulfilled') {
        setMapping(current.value)
      } else if (current.reason?.status === 404) {
        setMapping(null)
      } else {
        throw current.reason
      }
      if (audit.status === 'fulfilled') {
        setHistory(audit.value.history || [])
      } else {
        throw audit.reason
      }
    } catch (err) {
      if (isCurrent()) setError(err.message || 'Unable to load boundary mapping review data.')
    } finally {
      if (isCurrent()) setBusy(false)
    }
  }, [hasCurrentIdentity, identityKey, reconstructionId])

  useEffect(() => {
    requestIdRef.current += 1
    mutationIdRef.current += 1
    setMapping(null)
    setHistory([])
    setError('')
    if (hasCurrentIdentity) loadReview()
    return () => {
      requestIdRef.current += 1
      mutationIdRef.current += 1
    }
  }, [hasCurrentIdentity, identityKey, loadReview])

  useEffect(() => {
    if (!mapping) {
      setForm(EMPTY)
      setConfirmMappingAccuracy(false)
      return
    }
    const loadDirection = mapping.load_mapping.direction
    const supportDirection = mapping.support_mapping.constraint_direction || [0, 1, 0]
    setForm({
      loadInterface: mapping.load_mapping.physical_interface_description,
      loadType: mapping.load_mapping.load_type,
      loadDirectionX: String(loadDirection[0]),
      loadDirectionY: String(loadDirection[1]),
      loadDirectionZ: String(loadDirection[2]),
      loadMagnitude: String(mapping.load_mapping.magnitude),
      loadUnits: mapping.load_mapping.units,
      supportInterface: mapping.support_mapping.physical_interface_description,
      supportType: mapping.support_mapping.support_type,
      supportDirectionX: String(supportDirection[0]),
      supportDirectionY: String(supportDirection[1]),
      supportDirectionZ: String(supportDirection[2]),
      approvalNote: mapping.approval_note || '',
    })
    setConfirmMappingAccuracy(false)
    setConfirmEngineeringReview(false)
  }, [mapping])

  function update(name, value) {
    setForm((current) => ({ ...current, [name]: value }))
  }

  async function refreshHistory(requestedIdentity, operationId) {
    const audit = await getFEABoundaryMappingHistory(reconstructionId)
    if (
      currentIdentityRef.current === requestedIdentity &&
      mutationIdRef.current === operationId
    ) {
      setHistory(audit.history || [])
    }
  }

  async function saveMapping(event) {
    event.preventDefault()
    if (!hasCurrentIdentity) {
      setError('A current validated region selection is required before mapping physical interfaces.')
      return
    }
    const requestedIdentity = identityKey
    const operationId = ++mutationIdRef.current
    const isCurrent = () =>
      currentIdentityRef.current === requestedIdentity &&
      mutationIdRef.current === operationId
    setBusy(true)
    setError('')
    try {
      const saved = await saveFEABoundaryMapping(reconstructionId, {
        expected_region_revision: regionSelection.region_revision,
        expected_mapping_revision: mapping?.mapping_revision || 0,
        msh_sha256: regionSelection.msh_sha256,
        source_stl_sha256: regionSelection.source_stl_sha256,
        confirm_mapping_accuracy: confirmMappingAccuracy,
        load_mapping: {
          physical_interface_description: form.loadInterface,
          load_type: form.loadType,
          direction: [
            Number(form.loadDirectionX),
            Number(form.loadDirectionY),
            Number(form.loadDirectionZ),
          ],
          magnitude: Number(form.loadMagnitude),
          units: form.loadUnits,
        },
        support_mapping: {
          physical_interface_description: form.supportInterface,
          support_type: form.supportType,
          constraint_direction: form.supportType === 'roller'
            ? [
                Number(form.supportDirectionX),
                Number(form.supportDirectionY),
                Number(form.supportDirectionZ),
              ]
            : null,
        },
      })
      if (!isCurrent()) return
      if (!isCurrentMapping(saved, regionSelection, reconstructionId, readiness) || saved.review_status !== 'PENDING_REVIEW') {
        throw new Error('Save response does not match the current selected region revision.')
      }
      setMapping(saved)
      setConfirmMappingAccuracy(false)
      await refreshHistory(requestedIdentity, operationId)
    } catch (err) {
      if (isCurrent()) setError(err.message || 'Unable to save the physical boundary mapping.')
    } finally {
      if (isCurrent()) setBusy(false)
    }
  }

  async function approveMapping() {
    if (
      !mapping ||
      !isCurrentMapping(mapping, regionSelection, reconstructionId, readiness) ||
      mapping.review_status !== 'PENDING_REVIEW'
    ) {
      setError('Only a pending mapping for the current region revision can be reviewed.')
      return
    }
    const requestedIdentity = identityKey
    const operationId = ++mutationIdRef.current
    const isCurrent = () =>
      currentIdentityRef.current === requestedIdentity &&
      mutationIdRef.current === operationId
    setBusy(true)
    setError('')
    try {
      const approved = await approveFEABoundaryMapping(reconstructionId, {
        expected_region_revision: regionSelection.region_revision,
        expected_mapping_revision: mapping.mapping_revision,
        confirm_independent_review: confirmEngineeringReview,
        approval_note: form.approvalNote,
      })
      if (!isCurrent()) return
      if (!isCurrentMapping(approved, regionSelection, reconstructionId, readiness) || approved.review_status !== 'APPROVED') {
        throw new Error('Approval response does not match the current selected region revision.')
      }
      setMapping(approved)
      setConfirmEngineeringReview(false)
      await refreshHistory(requestedIdentity, operationId)
    } catch (err) {
      if (isCurrent()) setError(err.message || 'Unable to record the engineering review.')
    } finally {
      if (isCurrent()) setBusy(false)
    }
  }

  const mappingIsCurrent = isCurrentMapping(mapping, regionSelection, reconstructionId, readiness)
  const unitsByType = {
    force: ['N', 'kN'],
    pressure: ['Pa', 'kPa', 'MPa'],
    moment: ['N*m', 'N*mm'],
  }
  return (
    <div className="ws-subblock">
      <div className="ws-subblock-head">
        <strong>Physical Boundary-Condition Mapping</strong>
        <StatusBadge tone={mappingIsCurrent && mapping?.review_status === 'APPROVED' ? 'saved' : 'pending'}>
          {mappingIsCurrent ? mapping.review_status : mapping?.review_status === 'STALE' ? 'STALE' : 'PENDING REVIEW'}
        </StatusBadge>
      </div>
      <p className="ws-muted-note">
        Selected mesh nodes are not physical interfaces. Describe and verify the actual load and mounting interfaces separately.
        This application has no authenticated reviewer identity; recorded approval is self-attested, not a verified engineering sign-off.
      </p>
      {hasCurrentIdentity ? (
        <p className="ws-muted-note">
          Bound to region revision {regionSelection.region_revision}: {regionSelection.load_node_ids.length} selected load node(s),
          {' '}{regionSelection.support_node_ids.length} selected support node(s).
        </p>
      ) : (
        <p className="ws-validation-error">Save a current mesh-node selection before adding physical boundary mappings.</p>
      )}
      {mapping?.review_status === 'STALE' && (
        <p className="ws-validation-error" role="note">
          This saved physical mapping is stale. Review and save it again against the current region revision before requesting approval.
        </p>
      )}
      {hasCurrentIdentity && (
        <form className="ws-fea-form" onSubmit={saveMapping}>
          <strong>Physical load application interface</strong>
          <label className="ws-fea-field">
            <span>Actual interface description</span>
            <input maxLength={500} minLength={5} onChange={(event) => update('loadInterface', event.target.value)} required value={form.loadInterface} />
          </label>
          <div className="ws-fea-grid">
            <label className="ws-fea-field">
              <span>Load type</span>
              <select onChange={(event) => {
                const nextType = event.target.value
                update('loadType', nextType)
                update('loadUnits', unitsByType[nextType][0])
              }} value={form.loadType}>
                <option value="force">Force</option>
                <option value="pressure">Pressure</option>
                <option value="moment">Moment</option>
              </select>
            </label>
            <label className="ws-fea-field">
              <span>Magnitude</span>
              <input min="0" onChange={(event) => update('loadMagnitude', event.target.value)} required step="any" type="number" value={form.loadMagnitude} />
            </label>
            <label className="ws-fea-field">
              <span>Units</span>
              <select onChange={(event) => update('loadUnits', event.target.value)} value={form.loadUnits}>
                {unitsByType[form.loadType].map((unit) => <option key={unit} value={unit}>{unit}</option>)}
              </select>
            </label>
          </div>
          <strong>Load direction (global X, Y, Z)</strong>
          <div className="ws-fea-grid">
            {['loadDirectionX', 'loadDirectionY', 'loadDirectionZ'].map((name, index) => (
              <label className="ws-fea-field" key={name}>
                <span>{['Direction X', 'Direction Y', 'Direction Z'][index]}</span>
                <input onChange={(event) => update(name, event.target.value)} required step="any" type="number" value={form[name]} />
              </label>
            ))}
          </div>
          <strong>Physical support interface</strong>
          <label className="ws-fea-field">
            <span>Actual mounting/support interface description</span>
            <input maxLength={500} minLength={5} onChange={(event) => update('supportInterface', event.target.value)} required value={form.supportInterface} />
          </label>
          <label className="ws-fea-field">
            <span>Support type</span>
            <select onChange={(event) => update('supportType', event.target.value)} value={form.supportType}>
              <option value="fixed">Fixed</option>
              <option value="pinned">Pinned</option>
              <option value="roller">Roller</option>
            </select>
          </label>
          {form.supportType === 'roller' && (
            <>
              <strong>Constraint direction (global X, Y, Z)</strong>
              <div className="ws-fea-grid">
                {['supportDirectionX', 'supportDirectionY', 'supportDirectionZ'].map((name, index) => (
                  <label className="ws-fea-field" key={name}>
                    <span>{['Constraint X', 'Constraint Y', 'Constraint Z'][index]}</span>
                    <input onChange={(event) => update(name, event.target.value)} required step="any" type="number" value={form[name]} />
                  </label>
                ))}
              </div>
            </>
          )}
          <label className="ws-checkbox-row">
            <input checked={confirmMappingAccuracy} onChange={(event) => setConfirmMappingAccuracy(event.target.checked)} type="checkbox" />
            <span>I confirm these physical assumptions are explicit and independently checked, not inferred from node selection.</span>
          </label>
          <div className="ws-export-row">
            <button className="ws-primary-button" disabled={busy || !confirmMappingAccuracy || readiness?.tetrahedral_mesh_validation_status !== 'VALIDATED'} type="submit">
              {busy ? 'Saving review…' : 'Save Mapping as Pending Review'}
            </button>
          </div>
        </form>
      )}
      {mappingIsCurrent && mapping?.review_status === 'PENDING_REVIEW' && (
        <div className="ws-subblock">
          <strong>Independent engineering review</strong>
          <label className="ws-fea-field">
            <span>Review note</span>
            <textarea maxLength={1000} minLength={10} onChange={(event) => update('approvalNote', event.target.value)} required rows={3} value={form.approvalNote} />
          </label>
          <label className="ws-checkbox-row">
            <input checked={confirmEngineeringReview} onChange={(event) => setConfirmEngineeringReview(event.target.checked)} type="checkbox" />
            <span>I independently reviewed the physical interfaces, load type, direction, magnitude, units, and support semantics.</span>
          </label>
          <button className="ws-subtle-button" disabled={busy || !confirmEngineeringReview || form.approvalNote.trim().length < 10} onClick={approveMapping} type="button">
            Record Self-Attested Review
          </button>
        </div>
      )}
      {mappingIsCurrent && mapping?.review_status === 'APPROVED' && (
        <p className="ws-validation-error" role="note">
          Review recorded at mapping revision {mapping.mapping_revision}, but the reviewer is unauthenticated and solver execution remains blocked.
        </p>
      )}
      {history.length > 0 && (
        <details className="ws-subblock">
          <summary>Mapping audit history ({history.length} events)</summary>
          <ol className="ws-limitations-list">
            {history.slice(-20).map((entry) => (
              <li key={entry.mapping_revision}>
                Revision {entry.mapping_revision}: {entry.action.toLowerCase()} for region revision {entry.region_revision}
                {' '}at {new Date(entry.changed_at).toLocaleString()}.
              </li>
            ))}
          </ol>
        </details>
      )}
      {busy && <p className="ws-muted-note">Loading or saving boundary mapping…</p>}
      {error && <p className="ws-validation-error" role="alert">{error}</p>}
    </div>
  )
}
