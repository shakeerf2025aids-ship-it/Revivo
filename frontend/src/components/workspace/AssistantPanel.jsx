import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  FileImage,
  FileText,
  Info,
  Layers3,
  LoaderCircle,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  WandSparkles,
} from 'lucide-react'
import { analyzeProductImage } from '../../services/api'
import StatusBadge from '../common/StatusBadge'
import GeometryValidationSection from './GeometryValidationSection'
import ReconstructionSection from './ReconstructionSection'

const IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png'])
const UNSUPPORTED_3D_EXTENSIONS = new Set(['stl', 'obj', 'ply', 'glb', 'gltf', 'step', 'stp', 'iges'])
const ALLOWED_MIME_TYPES = new Set(['image/jpeg', 'image/png'])
const MAX_FILE_SIZE = 10 * 1024 * 1024 // 10 MB

const PROVENANCE_LABELS = {
  image_observation: 'image_observation',
  user_provided: 'user_provided',
  measured: 'measured',
  estimated: 'estimated',
  calculated: 'calculated',
  simulated: 'simulated',
}

function getExtension(fileName) {
  return fileName.split('.').pop()?.toLowerCase() ?? ''
}

function formatFileSize(size) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

function ProvenanceTag({ value }) {
  const label = PROVENANCE_LABELS[value] ?? 'image_observation'
  return <span className={`ws-provenance-tag ws-provenance-tag--${label}`}>{label}</span>
}

function FeatureGroup({ title, items }) {
  if (!items || items.length === 0) return null
  return (
    <div className="ws-feature-group">
      <h5>{title}</h5>
      <ul className="ws-analysis-list">
        {items.map((item, idx) => (
          <li key={`${title}-${item.feature}-${idx}`}>
            <div className="ws-analysis-list-head">
              <strong>{item.feature}</strong>
              <ProvenanceTag value={item.provenance} />
            </div>
            <p>{item.description}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}

function ProductUpload({
  selectedFile,
  previewUrl,
  metadata,
  onMetadataChange,
  onSelectFile,
  onClearFile,
  onAnalyze,
  analysisState,
  validationMessage,
  setValidationMessage,
}) {
  const imageInputRef = useRef(null)
  const [dragActive, setDragActive] = useState(false)

  function validateAndSelect(file) {
    const extension = getExtension(file.name)
    if (UNSUPPORTED_3D_EXTENSIONS.has(extension)) {
      setValidationMessage(
        '3D scan uploads are not supported in Phase 4. Choose a JPG, JPEG, or PNG product image.',
      )
      return
    }

    if (!IMAGE_EXTENSIONS.has(extension)) {
      setValidationMessage('Unsupported file type. Upload a JPG, JPEG, or PNG image.')
      return
    }

    if (file.type && !ALLOWED_MIME_TYPES.has(file.type.toLowerCase())) {
      setValidationMessage('Unsupported image MIME type. Upload a valid JPEG or PNG file.')
      return
    }

    if (file.size === 0) {
      setValidationMessage('Selected image file is empty.')
      return
    }

    if (file.size > MAX_FILE_SIZE) {
      setValidationMessage('Image exceeds the 10 MB upload size limit.')
      return
    }

    setValidationMessage('')
    onSelectFile(file)
  }

  function handleDrop(event) {
    event.preventDefault()
    setDragActive(false)
    const file = event.dataTransfer.files[0]
    if (file) validateAndSelect(file)
  }

  function handleClear() {
    if (imageInputRef.current) imageInputRef.current.value = ''
    onClearFile()
  }

  const isAnalyzing = analysisState === 'analyzing'

  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">1.</span>
        <h3>Upload Product</h3>
        <StatusBadge
          tone={
            analysisState === 'completed'
              ? 'saved'
              : analysisState === 'failed'
                ? 'unsaved'
                : 'pending'
          }
        >
          {analysisState === 'waiting' && 'Waiting for upload'}
          {analysisState === 'uploaded' && 'Image uploaded'}
          {analysisState === 'analyzing' && 'Analyzing…'}
          {analysisState === 'completed' && 'Image analyzed'}
          {analysisState === 'failed' && 'Analysis failed'}
        </StatusBadge>
      </div>
      <div
        className={`ws-drop-zone${dragActive ? ' is-drag-active' : ''}`}
        onDragEnter={(event) => {
          event.preventDefault()
          setDragActive(true)
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) {
            setDragActive(false)
          }
        }}
        onDragOver={(event) => event.preventDefault()}
        onDrop={handleDrop}
      >
        <Upload aria-hidden="true" className="ws-drop-icon" size={22} />
        <strong>Drop a product image here</strong>
        <span>Upload a JPG, JPEG, or PNG image for Gemini Vision analysis</span>
        <div className="ws-upload-actions">
          <button
            className="ws-subtle-button"
            disabled={isAnalyzing}
            onClick={() => imageInputRef.current?.click()}
            type="button"
          >
            <FileImage aria-hidden="true" size={14} />
            Choose Image
          </button>
        </div>
        <input
          accept=".jpg,.jpeg,.png,image/jpeg,image/png"
          aria-label="Choose product image"
          className="ws-visually-hidden"
          onChange={(event) => {
            const file = event.target.files?.[0]
            if (file) validateAndSelect(file)
          }}
          ref={imageInputRef}
          type="file"
        />
      </div>
      <p className="ws-supported-formats">
        Supported: JPG, JPEG, PNG · Max 10 MB (3D scans not supported in Phase 4)
      </p>
      {validationMessage && (
        <p className="ws-validation-error" role="alert">
          {validationMessage}
        </p>
      )}
      {selectedFile && (
        <div aria-live="polite" className="ws-selected-file">
          {previewUrl ? (
            <img alt="Selected product preview" className="ws-upload-thumb" src={previewUrl} />
          ) : (
            <FileText aria-hidden="true" size={17} />
          )}
          <div className="ws-selected-file-copy">
            <strong title={selectedFile.name}>{selectedFile.name}</strong>
            <span>{formatFileSize(selectedFile.size)} · ready for analysis</span>
          </div>
          <button
            aria-label={`Remove ${selectedFile.name}`}
            className="ws-icon-button ws-remove-file"
            disabled={isAnalyzing}
            onClick={handleClear}
            title="Remove selected file"
            type="button"
          >
            <Trash2 size={15} />
          </button>
        </div>
      )}

      <div className="ws-context-fields">
        <label className="ws-field-row" htmlFor="upload-product-name">
          <span>Product Name (opt.)</span>
          <input
            disabled={isAnalyzing}
            id="upload-product-name"
            maxLength={160}
            onChange={(event) => onMetadataChange('productName', event.target.value)}
            placeholder="e.g. Mounting bracket"
            type="text"
            value={metadata.productName}
          />
        </label>
        <label className="ws-field-row" htmlFor="upload-material">
          <span>Material (opt.)</span>
          <input
            disabled={isAnalyzing}
            id="upload-material"
            maxLength={160}
            onChange={(event) => onMetadataChange('material', event.target.value)}
            placeholder="e.g. Mild steel"
            type="text"
            value={metadata.material}
          />
        </label>
        <label className="ws-field-row" htmlFor="upload-application">
          <span>Application (opt.)</span>
          <input
            disabled={isAnalyzing}
            id="upload-application"
            maxLength={300}
            onChange={(event) => onMetadataChange('application', event.target.value)}
            placeholder="e.g. Automotive mounting"
            type="text"
            value={metadata.application}
          />
        </label>
      </div>

      <button
        className="ws-analyze-button"
        disabled={!selectedFile || isAnalyzing}
        onClick={onAnalyze}
        type="button"
      >
        {isAnalyzing ? (
          <>
            <LoaderCircle aria-hidden="true" className="ws-spin" size={15} />
            Analyzing Image…
          </>
        ) : (
          <>
            <Sparkles aria-hidden="true" size={15} />
            Analyze Product Image
          </>
        )}
      </button>
    </section>
  )
}

function ComponentAnalysis({ analysisState, analysisResult, analysisError }) {
  const statusBadge = (() => {
    switch (analysisState) {
      case 'uploaded':
        return <StatusBadge tone="pending">Image uploaded</StatusBadge>
      case 'analyzing':
        return <StatusBadge tone="unsaved">Analysis in progress</StatusBadge>
      case 'completed':
        return <StatusBadge tone="saved">Analysis completed</StatusBadge>
      case 'failed':
        return <StatusBadge tone="unsaved">Analysis failed</StatusBadge>
      default:
        return <StatusBadge tone="pending">Waiting for upload</StatusBadge>
    }
  })()

  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">2.</span>
        <h3>AI Analysis — Component Understanding</h3>
        {statusBadge}
      </div>

      {analysisState === 'waiting' && (
        <div className="ws-analysis-empty">
          <Bot aria-hidden="true" size={24} />
          <p>Waiting for upload.</p>
          <span>Select a JPG, JPEG, or PNG image above to begin Gemini Vision analysis.</span>
        </div>
      )}

      {analysisState === 'uploaded' && (
        <div className="ws-analysis-empty">
          <FileImage aria-hidden="true" size={24} />
          <p>Image uploaded and ready.</p>
          <span>Add optional context above, then click Analyze Product Image.</span>
        </div>
      )}

      {analysisState === 'analyzing' && (
        <div className="ws-analysis-empty">
          <LoaderCircle aria-hidden="true" className="ws-spin" size={24} />
          <p>Analysis in progress…</p>
          <span>Validating image and running Engineering Intelligence Agent.</span>
        </div>
      )}

      {analysisState === 'failed' && analysisError && (
        <div className="ws-analysis-error" role="alert">
          <div className="ws-analysis-error-head">
            <AlertTriangle aria-hidden="true" size={16} />
            <strong>Analysis Failed</strong>
          </div>
          <p>{analysisError.message}</p>
          {analysisError.code === 'missing_api_key' && (
            <div className="ws-config-instructions">
              <strong>Configure Gemini API key in backend/.env:</strong>
              <pre>
                GOOGLE_API_KEY=your_api_key_here{'\n'}
                GEMINI_MODEL=gemini-2.5-flash
              </pre>
              <span>Restart the FastAPI backend after saving backend/.env.</span>
            </div>
          )}
        </div>
      )}

      {analysisState === 'completed' && analysisResult && (
        <div className="ws-analysis-results">
          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>1. Component Identification</h4>
              <ProvenanceTag value={analysisResult.component_identification.provenance} />
            </div>
            <dl className="ws-analysis-fields">
              <div>
                <dt>Likely Component</dt>
                <dd>{analysisResult.component_identification.likely_component_name}</dd>
              </div>
              <div>
                <dt>Component Type</dt>
                <dd>{analysisResult.component_identification.component_type}</dd>
              </div>
              {analysisResult.component_identification.user_provided_name && (
                <div>
                  <dt>
                    Supplied Name{' '}
                    <ProvenanceTag value={analysisResult.component_identification.user_name_provenance} />
                  </dt>
                  <dd>{analysisResult.component_identification.user_provided_name}</dd>
                </div>
              )}
            </dl>
          </div>

          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>2. Visible Geometry</h4>
              <ProvenanceTag value={analysisResult.visible_geometry.provenance} />
            </div>
            <p className="ws-result-summary">{analysisResult.visible_geometry.summary}</p>
            <dl className="ws-analysis-fields">
              <div>
                <dt>Visible Hole Count</dt>
                <dd>
                  {analysisResult.visible_geometry.hole_count_determinable &&
                  analysisResult.visible_geometry.visible_hole_count !== null
                    ? analysisResult.visible_geometry.visible_hole_count
                    : 'Cannot be reliably determined'}
                </dd>
              </div>
              <div>
                <dt>Hole Observation</dt>
                <dd>{analysisResult.visible_geometry.hole_count_note}</dd>
              </div>
              <div>
                <dt>Hidden Geometry</dt>
                <dd>Unknown (occluded/unseen faces)</dd>
              </div>
            </dl>
            <FeatureGroup title="Visible Features" items={analysisResult.visible_geometry.features} />
            <FeatureGroup title="Visible Bends" items={analysisResult.visible_geometry.visible_bends} />
            <FeatureGroup title="Visible Flanges" items={analysisResult.visible_geometry.visible_flanges} />
            <FeatureGroup title="Visible Edges" items={analysisResult.visible_geometry.visible_edges} />
            <FeatureGroup title="Visible Cut-outs" items={analysisResult.visible_geometry.visible_cutouts} />
          </div>

          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>3. Material &amp; Application</h4>
            </div>
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Visual Surface Appearance</strong>
                <ProvenanceTag value={analysisResult.material_observations.visual_provenance} />
              </div>
              <p>{analysisResult.material_observations.visual_appearance}</p>
              <p className="ws-muted-note">{analysisResult.material_observations.note}</p>
            </div>
            {analysisResult.material_observations.user_provided_material && (
              <div className="ws-subblock">
                <div className="ws-subblock-head">
                  <strong>User-Provided Material</strong>
                  <ProvenanceTag value={analysisResult.material_observations.user_material_provenance} />
                </div>
                <p>{analysisResult.material_observations.user_provided_material}</p>
              </div>
            )}
            <div className="ws-subblock">
              <div className="ws-subblock-head">
                <strong>Likely Function</strong>
                <ProvenanceTag value={analysisResult.application_context.function_provenance} />
              </div>
              <p>{analysisResult.application_context.likely_function}</p>
              <p className="ws-muted-note">{analysisResult.application_context.function_uncertainty}</p>
            </div>
            {analysisResult.application_context.user_provided_application && (
              <div className="ws-subblock">
                <div className="ws-subblock-head">
                  <strong>User-Provided Application</strong>
                  <ProvenanceTag value={analysisResult.application_context.user_application_provenance} />
                </div>
                <p>{analysisResult.application_context.user_provided_application}</p>
              </div>
            )}
          </div>

          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>4. Known &amp; Unknown Dimensions</h4>
            </div>
            <div className="ws-subblock">
              <h5>Known Dimensions</h5>
              {analysisResult.known_dimensions.length === 0 ? (
                <p className="ws-muted-note">
                  None supplied or measured. A single uncalibrated image cannot establish physical dimensions.
                </p>
              ) : (
                <ul className="ws-analysis-list">
                  {analysisResult.known_dimensions.map((dim, idx) => (
                    <li key={`${dim.name}-${idx}`}>
                      <div className="ws-analysis-list-head">
                        <strong>
                          {dim.name}: {dim.value} {dim.unit ?? ''}
                        </strong>
                        <ProvenanceTag value={dim.provenance} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="ws-subblock">
              <h5>Unknown Dimensions</h5>
              <ul className="ws-analysis-list">
                {analysisResult.unknown_dimensions.map((dim, idx) => (
                  <li key={`${dim.name}-${idx}`}>
                    <strong>{dim.name}</strong>
                    <p>{dim.reason}</p>
                    <p className="ws-muted-note">Needed: {dim.required_measurement}</p>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>5. Engineering Observations</h4>
            </div>
            <ul className="ws-analysis-list">
              {analysisResult.engineering_observations.map((obs, idx) => (
                <li key={`${obs.category}-${idx}`}>
                  <div className="ws-analysis-list-head">
                    <span className="ws-obs-category">
                      {obs.category === 'observation' ? 'Observation' : 'Engineering Consideration'}
                    </span>
                    <ProvenanceTag value={obs.provenance} />
                  </div>
                  <p>{obs.statement}</p>
                  <p className="ws-muted-note">Basis: {obs.basis}</p>
                </li>
              ))}
            </ul>
          </div>

          <div className="ws-result-card">
            <div className="ws-result-card-head">
              <h4>6. Confidence &amp; Limitations</h4>
              <StatusBadge tone="pending">
                {analysisResult.confidence_and_limitations.confidence_level} (
                {Math.round(analysisResult.confidence_and_limitations.confidence_score * 100)}%)
              </StatusBadge>
            </div>
            <p className="ws-result-summary">
              {analysisResult.confidence_and_limitations.uncertainty_summary}
            </p>
            <ul className="ws-limitations-list">
              {analysisResult.confidence_and_limitations.image_analysis_limitations.map((item, idx) => (
                <li key={`limitation-${idx}`}>{item}</li>
              ))}
            </ul>
            <div className="ws-safety-flags">
              <StatusBadge tone="unsaved">Not manufacturing-ready</StatusBadge>
              <StatusBadge tone="unsaved">Structural safety unverified</StatusBadge>
            </div>
            <p className="ws-workflow-footnote">
              Model: {analysisResult.workflow_metadata.model_used} · Agent:{' '}
              {analysisResult.workflow_metadata.agent_name}
            </p>
          </div>
        </div>
      )}
    </section>
  )
}

function EngineeringRequirements({ onNotice }) {
  const [requirements, setRequirements] = useState({
    description: '',
    weightReduction: '',
    material: '',
    manufacturing: '',
    preserveHoles: true,
  })

  function updateField(field, value) {
    setRequirements((current) => ({ ...current, [field]: value }))
  }

  function handleSubmit(event) {
    event.preventDefault()
    onNotice('Redesign analysis will be available in the next development milestone.')
  }

  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">4.</span>
        <h3>Requirement Specification</h3>
        <ChevronDown aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>
      <form className="ws-requirements-form" onSubmit={handleSubmit}>
        <label className="ws-field-label" htmlFor="engineering-requirement">
          Engineering requirement
        </label>
        <textarea
          id="engineering-requirement"
          onChange={(event) => updateField('description', event.target.value)}
          placeholder="Describe the design requirement…"
          rows={3}
          value={requirements.description}
        />

        <label className="ws-field-row" htmlFor="target-weight">
          <span>Target Weight Reduction</span>
          <span className="ws-input-with-suffix">
            <input
              id="target-weight"
              max="100"
              min="0"
              onChange={(event) => updateField('weightReduction', event.target.value)}
              placeholder="—"
              type="number"
              value={requirements.weightReduction}
            />
            <span>%</span>
          </span>
        </label>

        <label className="ws-field-row" htmlFor="material-preference">
          <span>Material Preference</span>
          <input
            id="material-preference"
            onChange={(event) => updateField('material', event.target.value)}
            placeholder="Not specified"
            type="text"
            value={requirements.material}
          />
        </label>

        <label className="ws-field-row" htmlFor="manufacturing-method">
          <span>Manufacturing Method</span>
          <select
            id="manufacturing-method"
            onChange={(event) => updateField('manufacturing', event.target.value)}
            value={requirements.manufacturing}
          >
            <option value="">Not specified</option>
            <option value="sheet-metal">Sheet metal fabrication</option>
            <option value="machining">Machining</option>
            <option value="casting">Casting</option>
            <option value="additive">Additive manufacturing</option>
          </select>
        </label>

        <label className="ws-checkbox-row">
          <input
            checked={requirements.preserveHoles}
            onChange={(event) => updateField('preserveHoles', event.target.checked)}
            type="checkbox"
          />
          <span>Preserve mounting holes</span>
        </label>

        <button className="ws-generate-button" type="submit">
          <WandSparkles aria-hidden="true" size={17} />
          Generate Redesign
        </button>
      </form>
    </section>
  )
}

function Recommendations() {
  return (
    <section className="ws-assistant-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">5.</span>
        <h3>Redesign Recommendations</h3>
        <Plus aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>
      <div className="ws-recommendation-empty">
        <Info aria-hidden="true" size={16} />
        Redesign recommendations will appear after later-phase geometry &amp; requirement agents.
      </div>
    </section>
  )
}

function CadStatus({ reconstruction }) {
  const canDownload = reconstruction?.status === 'completed' &&
    reconstruction?.mode === 'single_image_approx' &&
    reconstruction?.editable_assumptions?.profile_type === 'l_bracket'
  return (
    <section className="ws-assistant-section ws-cad-status-section">
      <div className="ws-assistant-section-title">
        <span className="ws-section-index">6.</span>
        <h3>CAD Generation</h3>
        <Layers3 aria-hidden="true" className="ws-collapse-icon" size={16} />
      </div>
      <div className="ws-cad-status-list">
        {[
          ['CAD generation', canDownload ? 'Concept source available' : 'Awaiting eligible reconstruction'],
          ['OpenSCAD output', canDownload ? 'Download enabled' : 'Not generated'],
          ['STL export', reconstruction?.available_formats?.includes('stl') ? 'Available' : 'Not available'],
        ].map(([label, status]) => (
          <div className="ws-cad-status-row" key={label}>
            <span>{label}</span>
            <StatusBadge tone="pending">{status}</StatusBadge>
          </div>
        ))}
      </div>
    </section>
  )
}

export default function AssistantPanel({
  onNotice,
  onCadSourceGenerated,
  onReconstructionChange,
  reconstruction,
}) {
  const [selectedFile, setSelectedFile] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [metadata, setMetadata] = useState({
    productName: '',
    material: '',
    application: '',
  })
  const [validationMessage, setValidationMessage] = useState('')
  const [analysisState, setAnalysisState] = useState('waiting')
  const [analysisResult, setAnalysisResult] = useState(null)
  const [analysisError, setAnalysisError] = useState(null)

  useEffect(() => {
    if (!selectedFile) {
      setPreviewUrl('')
      return undefined
    }
    const objectUrl = URL.createObjectURL(selectedFile)
    setPreviewUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [selectedFile])

  function handleSelectFile(file) {
    setSelectedFile(file)
    setAnalysisState('uploaded')
    setAnalysisResult(null)
    setAnalysisError(null)
  }

  function handleClearFile() {
    setSelectedFile(null)
    setValidationMessage('')
    setAnalysisState('waiting')
    setAnalysisResult(null)
    setAnalysisError(null)
  }

  function handleMetadataChange(field, value) {
    setMetadata((current) => ({ ...current, [field]: value }))
  }

  async function handleAnalyze() {
    if (!selectedFile) {
      setValidationMessage('Select a JPG, JPEG, or PNG image before running analysis.')
      return
    }

    setValidationMessage('')
    setAnalysisError(null)
    setAnalysisState('analyzing')

    try {
      const result = await analyzeProductImage({
        file: selectedFile,
        productName: metadata.productName,
        material: metadata.material,
        application: metadata.application,
      })
      setAnalysisResult(result)
      setAnalysisState('completed')
      onNotice?.('Product image analysis completed.')
    } catch (error) {
      const normalizedError = {
        code: error?.code || 'analysis_failed',
        message: error?.message || 'Unable to analyze the uploaded product image.',
      }
      setAnalysisError(normalizedError)
      setAnalysisState('failed')
      onNotice?.(normalizedError.message)
    }
  }

  return (
    <aside aria-label="AI Design Assistant" className="ws-panel ws-assistant-panel">
      <div className="ws-assistant-heading">
        <div className="ws-assistant-bot-icon">
          <Bot aria-hidden="true" size={22} />
        </div>
        <div>
          <h2>AI Agent — Design Assistant</h2>
          <span>Analyse · Extract · Redesign · Generate</span>
        </div>
      </div>
      <div className="ws-assistant-scroll">
        <ProductUpload
          analysisState={analysisState}
          metadata={metadata}
          onAnalyze={handleAnalyze}
          onClearFile={handleClearFile}
          onMetadataChange={handleMetadataChange}
          onSelectFile={handleSelectFile}
          previewUrl={previewUrl}
          selectedFile={selectedFile}
          setValidationMessage={setValidationMessage}
          validationMessage={validationMessage}
        />
        <ComponentAnalysis
          analysisError={analysisError}
          analysisResult={analysisResult}
          analysisState={analysisState}
        />
        <ReconstructionSection
          analysisResult={analysisResult}
          onNotice={onNotice}
          onCadSourceGenerated={onCadSourceGenerated}
          onReconstructionChange={onReconstructionChange}
          reconstruction={reconstruction}
          singleImageFile={selectedFile}
        />
        <GeometryValidationSection
          onNotice={onNotice}
          onReconstructionChange={onReconstructionChange}
          reconstruction={reconstruction}
        />
        <EngineeringRequirements onNotice={onNotice} />
        <Recommendations />
        <CadStatus reconstruction={reconstruction} />
      </div>
    </aside>
  )
}
