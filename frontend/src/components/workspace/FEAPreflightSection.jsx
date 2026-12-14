import { useEffect, useState } from 'react'
import { Activity, AlertTriangle, LoaderCircle } from 'lucide-react'
import { getFEACapabilities, runFEAPreflight } from '../../services/api'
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
}

function Field({ label, name, value, onChange, type = 'number', placeholder = '' }) {
  return (
    <label className="ws-fea-field">
      <span>{label}</span>
      <input
        name={name}
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(name, event.target.value)}
        required={name !== 'density_kg_m3'}
        step={type === 'number' ? 'any' : undefined}
      />
    </label>
  )
}

export default function FEAPreflightSection() {
  const [values, setValues] = useState(EMPTY)
  const [capabilities, setCapabilities] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [probing, setProbing] = useState(true)

  useEffect(() => {
    let cancelled = false
    getFEACapabilities()
      .then((data) => { if (!cancelled) setCapabilities(data) })
      .catch((err) => { if (!cancelled) setError(err.message || 'Unable to check solver availability.') })
      .finally(() => { if (!cancelled) setProbing(false) })
    return () => { cancelled = true }
  }, [])

  function update(name, value) {
    setValues((current) => ({ ...current, [name]: value }))
    setResult(null)
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setResult(null)
    setLoading(true)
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
    }
    if (values.density_kg_m3.trim()) payload.density_kg_m3 = Number(values.density_kg_m3)
    try {
      setResult(await runFEAPreflight(payload))
    } catch (err) {
      setError(err.message || 'FEA preflight failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section aria-label="FEA Input Preflight" className="ws-assistant-section ws-fea-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">7.</span>
        <h3>Structural Analysis (FEA)</h3>
        <Activity aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>
      <p className="ws-muted-note">
        Enter verified material properties and a defined load case. This step checks inputs and solver availability only. It does not run a structural simulation.
      </p>
      <div className="ws-cad-status-list">
        <div className="ws-cad-status-row">
          <span>FreeCAD</span>
          <StatusBadge tone={capabilities?.freecad?.available ? 'saved' : 'pending'}>
            {probing ? 'CHECKING' : capabilities?.freecad?.available ? 'AVAILABLE' : 'NOT AVAILABLE'}
          </StatusBadge>
        </div>
        <div className="ws-cad-status-row">
          <span>CalculiX</span>
          <StatusBadge tone={capabilities?.calculix?.available ? 'saved' : 'pending'}>
            {probing ? 'CHECKING' : capabilities?.calculix?.available ? 'AVAILABLE' : 'NOT AVAILABLE'}
          </StatusBadge>
        </div>
      </div>
      <form className="ws-fea-form" onSubmit={handleSubmit}>
        <strong>Material properties</strong>
        <Field label="Material name / grade" name="material_name" type="text" value={values.material_name} onChange={update} placeholder="Enter verified grade" />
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
        <Field label="Load application description" name="load_description" type="text" value={values.load_description} onChange={update} placeholder="Where and how is the force applied?" />
        <Field label="Support / constraint description" name="support_description" type="text" value={values.support_description} onChange={update} placeholder="Which faces or interfaces are constrained?" />
        <button className="ws-primary-button" type="submit" disabled={loading || probing}>
          {loading ? <LoaderCircle className="ws-spin" size={14} /> : null}
          Validate FEA Inputs
        </button>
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
    </section>
  )
}
