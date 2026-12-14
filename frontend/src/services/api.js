import axios from 'axios'

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL

if (!apiBaseUrl) {
  throw new Error('VITE_API_BASE_URL must be set in the frontend environment.')
}

const normalizedBaseUrl = apiBaseUrl.replace(/\/+$/, '')

const api = axios.create({
  baseURL: normalizedBaseUrl,
  timeout: 5000,
})

function extractApiError(error, fallbackMessage) {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail
    const status = error.response?.status ?? 0

    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0]
      const field = Array.isArray(first?.loc) ? first.loc[first.loc.length - 1] : ''
      const message = first?.msg
        ? `${field ? `${field}: ` : ''}${first.msg}`
        : fallbackMessage
      const err = new Error(message)
      err.code = 'validation_error'
      err.status = status
      return err
    }

    if (detail && typeof detail === 'object') {
      const err = new Error(detail.message || fallbackMessage)
      err.code = detail.code || 'api_error'
      err.status = status
      return err
    }

    if (typeof detail === 'string' && detail.trim()) {
      const err = new Error(detail)
      err.code = 'api_error'
      err.status = status
      return err
    }

    if (error.code === 'ECONNABORTED') {
      const err = new Error('Request timed out while waiting for the backend.')
      err.code = 'timeout'
      err.status = 504
      return err
    }

    if (!error.response) {
      const err = new Error(
        `Unable to reach the RIVIVO backend at ${normalizedBaseUrl}. Ensure the FastAPI server is running.`,
      )
      err.code = 'network_error'
      err.status = 0
      return err
    }
  }

  return error instanceof Error ? error : new Error(fallbackMessage)
}

export function getApiUrl(path) {
  if (!path) return ''
  if (path.startsWith('http://') || path.startsWith('https://')) return path
  return `${normalizedBaseUrl}${path.startsWith('/') ? '' : '/'}${path}`
}

export async function getBackendHealth() {
  const response = await api.get('/health')
  return response.data
}

export async function analyzeProductImage({ file, productName, material, application }) {
  const formData = new FormData()
  formData.append('image', file)

  if (productName?.trim()) {
    formData.append('product_name', productName.trim())
  }
  if (material?.trim()) {
    formData.append('material', material.trim())
  }
  if (application?.trim()) {
    formData.append('application', application.trim())
  }

  try {
    const response = await api.post('/api/products/analyze', formData, {
      timeout: 30000,
    })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Product analysis failed.')
  }
}

export async function getReconstructionCapabilities() {
  try {
    const response = await api.get('/api/reconstructions/capabilities')
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to read reconstruction capabilities.')
  }
}

export async function createReconstruction({ mode, files, assumptions, multiviewOptions }) {
  const formData = new FormData()
  formData.append('mode', mode)

  for (const file of files) {
    formData.append('images', file)
  }

  if (mode === 'single_image_approx' && assumptions) {
    formData.append('profile_type', assumptions.profile_type)
    formData.append('base_length_units', String(assumptions.base_length_units))
    formData.append('flange_height_units', String(assumptions.flange_height_units))
    formData.append('width_units', String(assumptions.width_units))
    formData.append('thickness_units', String(assumptions.thickness_units))
    if (
      assumptions.calibrated_base_length_mm !== null &&
      assumptions.calibrated_base_length_mm !== undefined &&
      String(assumptions.calibrated_base_length_mm).trim() !== ''
    ) {
      formData.append('calibrated_base_length_mm', String(assumptions.calibrated_base_length_mm))
    }
  } else if (mode === 'multi_view_photogrammetry' && multiviewOptions) {
    formData.append('multiview_target', multiviewOptions.target || 'sparse_only')
    formData.append('enable_outlier_filtering', String(Boolean(multiviewOptions.enable_outlier_filtering)))
    if (multiviewOptions.outlier_std_ratio) {
      formData.append('outlier_std_ratio', String(multiviewOptions.outlier_std_ratio))
    }
    if (
      multiviewOptions.downsample_voxel_size !== null &&
      multiviewOptions.downsample_voxel_size !== undefined &&
      String(multiviewOptions.downsample_voxel_size).trim() !== '' &&
      Number(multiviewOptions.downsample_voxel_size) > 0
    ) {
      formData.append('downsample_voxel_size', String(multiviewOptions.downsample_voxel_size))
    }
    if (multiviewOptions.surface_method) {
      formData.append('surface_method', multiviewOptions.surface_method)
    }
  }

  try {
    const response = await api.post('/api/reconstructions', formData, {
      timeout: 60000,
    })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to start 3D reconstruction job.')
  }
}

export async function getReconstructionStatus(reconstructionId) {
  try {
    const response = await api.get(`/api/reconstructions/${reconstructionId}`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to retrieve reconstruction status.')
  }
}

export async function getReconstructionGeometry(reconstructionId) {
  try {
    const response = await api.get(`/api/reconstructions/${reconstructionId}/geometry`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to retrieve geometry metadata.')
  }
}

export async function updateReconstructionAssumptions(reconstructionId, assumptions) {
  try {
    const response = await api.patch(
      `/api/reconstructions/${reconstructionId}/assumptions`,
      assumptions,
      { timeout: 30000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to update reconstruction assumptions.')
  }
}

export async function createPlyTestFixture(kind = 'point_cloud') {
  try {
    const response = await api.post(`/api/reconstructions/fixtures/ply?kind=${encodeURIComponent(kind)}`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to create synthetic PLY test fixture.')
  }
}

export async function cleanupReconstructionIntermediates(reconstructionId) {
  try {
    const response = await api.delete(`/api/reconstructions/${reconstructionId}/intermediates`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to clean up intermediate reconstruction artifacts.')
  }
}

export async function generateSurfaceMesh(reconstructionId, options) {
  try {
    const response = await api.post(
      `/api/reconstructions/${reconstructionId}/surface-mesh`,
      options,
      { timeout: 60000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to generate surface mesh from point cloud.')
  }
}

export async function calibrateReconstruction(reconstructionId, payload) {
  try {
    const response = await api.post(
      `/api/reconstructions/${reconstructionId}/calibrate`,
      payload,
      { timeout: 30000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to apply physical scale calibration.')
  }
}

export async function validateReconstructionGeometry(reconstructionId, payload) {
  try {
    const response = await api.post(
      `/api/reconstructions/${reconstructionId}/validate`,
      payload,
      { timeout: 60000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Engineering geometry validation failed.')
  }
}

export async function downloadParameterizedCadSource(reconstructionId) {
  try {
    const response = await api.get(
      `/api/reconstructions/${reconstructionId}/cad-source`,
      { responseType: 'blob', timeout: 30000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to download parameterized OpenSCAD source.')
  }
}

export async function fetchCanonicalBracketSpec(assumptions, { applyCalibration = false } = {}) {
  try {
    const response = await api.post('/api/reconstructions/cad-spec', assumptions, {
      params: { apply_calibration: Boolean(applyCalibration) },
      timeout: 15000,
    })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Invalid L-bracket CAD parameters.')
  }
}

export async function renderParameterizedCadStl(
  reconstructionId,
  { applyCalibration = null, dimensionTolerance = 0.05 } = {},
) {
  try {
    const payload = {
      dimension_tolerance: Number(dimensionTolerance),
    }
    if (applyCalibration !== null && applyCalibration !== undefined) {
      payload.apply_calibration = Boolean(applyCalibration)
    }
    const response = await api.post(
      `/api/reconstructions/${reconstructionId}/cad-render`,
      payload,
      { timeout: 90000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to render and validate OpenSCAD STL.')
  }
}

export async function downloadRenderedCadStl(reconstructionId) {
  try {
    const response = await api.get(
      `/api/reconstructions/${reconstructionId}/cad-stl`,
      { responseType: 'blob', timeout: 30000 },
    )
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Failed to download rendered CAD STL.')
  }
}

export async function getFEACapabilities() {
  try {
    const response = await api.get('/api/fea/capabilities')
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to read FEA solver capabilities.')
  }
}

export async function runFEAPreflight(payload) {
  try {
    const response = await api.post('/api/fea/preflight', payload, { timeout: 15000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'FEA input preflight failed.')
  }
}

export async function getFEAVolumeMeshCapabilities() {
  try {
    const response = await api.get('/api/fea/volume-mesh/capabilities')
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to read Gmsh tetrahedral mesher capabilities.')
  }
}

export async function auditFEASurfaceMesh(reconstructionId) {
  try {
    const response = await api.post(`/api/fea/mesh-audit/${reconstructionId}`, {}, { timeout: 20000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'CAD surface mesh audit failed.')
  }
}

export async function generateFEATetrahedralMesh(reconstructionId) {
  try {
    const response = await api.post(`/api/fea/volume-mesh/${reconstructionId}`, {}, { timeout: 190000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Tetrahedral volume mesh generation failed.')
  }
}

export async function getFEAReadiness(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/readiness/${reconstructionId}`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to read FEA engineering readiness report.')
  }
}

export async function runFEASolver(reconstructionId, payload) {
  try {
    const response = await api.post(`/api/fea/solve/${reconstructionId}`, payload, { timeout: 190000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'FEA solver execution request failed.')
  }
}


export async function getFEARegionSelection(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/regions/${reconstructionId}`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to load saved FEA region selection.')
  }
}

export async function saveFEARegionSelection(reconstructionId, payload) {
  try {
    const response = await api.put(`/api/fea/regions/${reconstructionId}`, payload, { timeout: 30000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to save FEA region selection.')
  }
}

export async function getFEARegionSelectionHistory(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/regions/${reconstructionId}/history`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to load FEA region selection history.')
  }
}

export async function getFEABoundaryMapping(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/boundary-mapping/${reconstructionId}`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to load physical FEA boundary mapping.')
  }
}

export async function saveFEABoundaryMapping(reconstructionId, payload) {
  try {
    const response = await api.put(`/api/fea/boundary-mapping/${reconstructionId}`, payload, { timeout: 30000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to save physical FEA boundary mapping.')
  }
}

export async function approveFEABoundaryMapping(reconstructionId, payload) {
  try {
    const response = await api.post(`/api/fea/boundary-mapping/${reconstructionId}/approve`, payload, { timeout: 30000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to record FEA boundary mapping review.')
  }
}

export async function getFEABoundaryMappingHistory(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/boundary-mapping/${reconstructionId}/history`)
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to load physical FEA boundary mapping history.')
  }
}


export async function getFEAMeshPreview(reconstructionId) {
  try {
    const response = await api.get(`/api/fea/mesh-preview/${reconstructionId}`, { timeout: 60000 })
    return response.data
  } catch (error) {
    throw extractApiError(error, 'Unable to load the validated tetrahedral mesh preview.')
  }
}
