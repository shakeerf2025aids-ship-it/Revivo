export const IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png'])
export const ALLOWED_MIME_TYPES = new Set(['image/jpeg', 'image/png'])
export const MAX_FILE_SIZE = 10 * 1024 * 1024

export function getExtension(fileName = '') {
  return String(fileName).split('.').pop()?.toLowerCase() ?? ''
}

export function validateImageFile(file) {
  if (!file) return 'No image file provided.'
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

export function formatTuple(values) {
  if (!Array.isArray(values) || values.length !== 3) return '—'
  return values.map((v) => Number(v).toFixed(3)).join(' × ')
}

export function formatRegisteredViewsSummary(reconstruction) {
  if (!reconstruction) return '—'
  const sourceCount = reconstruction.source_image_count ?? reconstruction.source_images?.length ?? '—'
  if (
    reconstruction.registered_image_count !== null &&
    reconstruction.registered_image_count !== undefined
  ) {
    return `${reconstruction.registered_image_count} / ${sourceCount}`
  }
  return 'Not reported'
}

export function classifyArtifactBadge(artifactKind) {
  switch (artifactKind) {
    case 'sparse_point_cloud':
      return 'sparse_cloud'
    case 'dense_point_cloud_raw':
      return 'dense_raw'
    case 'dense_point_cloud_filtered':
      return 'dense_filtered'
    case 'surface_mesh':
      return 'surface_mesh'
    case 'calibrated_model':
      return 'calibrated_model'
    case 'synthetic_fixture':
      return 'synthetic_fixture'
    default:
      return 'approx_mesh'
  }
}

export function formatDataOriginLabel(qualityReport, reconstruction) {
  const origin =
    qualityReport?.data_origin ||
    (reconstruction?.is_synthetic_test_fixture || reconstruction?.mode === 'synthetic_ply_fixture'
      ? 'synthetic_test_fixture'
      : reconstruction?.mode === 'single_image_approx'
        ? 'single_image_approximation'
        : 'real_photogrammetry')

  switch (origin) {
    case 'synthetic_test_fixture':
      return 'Synthetic Test Fixture'
    case 'single_image_approximation':
      return 'Single-Image Approximation'
    default:
      return 'Real Photogrammetry'
  }
}

export function getCadBadgeTone(cadStatus) {
  switch (cadStatus) {
    case 'PASS':
      return 'saved'
    case 'FAILED':
      return 'failed'
    case 'WARNING':
      return 'unsaved'
    case 'NOT_AVAILABLE':
    default:
      return 'pending'
  }
}

export function deriveCadValidationUiState({ reconstruction, capabilities }) {
  const isEligibleConcept =
    reconstruction?.status === 'completed' &&
    reconstruction?.mode === 'single_image_approx' &&
    reconstruction?.editable_assumptions?.profile_type === 'l_bracket'

  const report = reconstruction?.cad_report || null
  const openscadAvailable =
    report !== null && report !== undefined
      ? Boolean(report.openscad_available)
      : Boolean(capabilities?.openscad_available)

  const openscadVersion = report?.openscad_version || capabilities?.openscad_version || null
  const openscadInstallHint =
    report?.openscad_install_hint || capabilities?.openscad_install_hint || capabilities?.openscad_error || null

  const renderingStatus = report
    ? report.rendering_status
    : !openscadAvailable
      ? 'NOT_AVAILABLE'
      : 'NOT_AVAILABLE'

  const stlExportStatus = report ? report.stl_export_status : 'NOT_AVAILABLE'
  const geometryValidationStatus = report ? report.geometry_validation_status : 'NOT_AVAILABLE'

  return {
    isEligibleConcept,
    openscadAvailable,
    openscadStatusLabel: openscadAvailable ? 'PASS' : 'NOT_AVAILABLE',
    openscadVersion,
    openscadInstallHint,
    renderingStatus,
    stlExportStatus,
    geometryValidationStatus,
    canDownloadScad: Boolean(isEligibleConcept),
    canDownloadStl: Boolean(isEligibleConcept && report?.stl_export_status === 'PASS'),
    report,
  }
}

export function getFeaStatusTone(status) {
  switch (status) {
    case 'VALIDATED':
    case 'SOLVED':
    case 'AVAILABLE':
    case 'SURFACE_MESH_AUDITED':
      return 'saved'
    case 'GENERATED':
    case 'PARTIALLY_AVAILABLE':
      return 'unsaved'
    case 'FAILED':
      return 'failed'
    case 'NOT_READY':
    case 'NOT_AVAILABLE':
    case 'NOT_RUN':
    default:
      return 'pending'
  }
}

export function deriveFeaReadinessUiState({ readiness, mesherCaps, reconstruction }) {
  const mesherAvailable =
    readiness !== null && readiness !== undefined
      ? Boolean(readiness.mesher_available)
      : Boolean(mesherCaps?.available)

  const mesherVersion = readiness?.mesher_version || mesherCaps?.version || null
  const mesherError = mesherCaps?.error || null
  const meshGenerationStatus =
    readiness?.tetrahedral_mesh_generation_status ||
    (mesherAvailable ? 'NOT_READY' : 'NOT_AVAILABLE')
  const meshValidationStatus =
    readiness?.tetrahedral_mesh_validation_status ||
    (mesherAvailable ? 'NOT_READY' : 'NOT_AVAILABLE')

  return {
    hasReconstruction: Boolean(reconstruction?.reconstruction_id && reconstruction?.status === 'completed'),
    mesherAvailable,
    mesherVersion,
    mesherError,
    overallStatus: readiness?.status || (mesherAvailable ? 'NOT_READY' : 'NOT_AVAILABLE'),
    meshGenerationStatus,
    meshValidationStatus,
    nodeCount: readiness?.node_count ?? 0,
    tetrahedronCount: readiness?.tetrahedron_count ?? 0,
    connectedRegions: readiness?.connected_volume_regions ?? 0,
    blockers: readiness?.blockers || [],
    warnings: readiness?.warnings || [],
  }
}
