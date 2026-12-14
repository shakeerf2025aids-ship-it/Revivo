import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

import {
  MAX_FILE_SIZE,
  classifyArtifactBadge,
  formatDataOriginLabel,
  formatRegisteredViewsSummary,
  formatTuple,
  getExtension,
  validateImageFile,
} from '../src/utils/reconstructionHelpers.js'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.resolve(__dirname, '..')

test('validateImageFile accepts valid JPG/PNG and rejects unsupported, empty, and oversized files', () => {
  assert.equal(validateImageFile({ name: 'view1.png', type: 'image/png', size: 2048 }), '')
  assert.equal(validateImageFile({ name: 'view2.JPG', type: 'image/jpeg', size: 4096 }), '')
  assert.match(
    validateImageFile({ name: 'mesh.stl', type: 'application/octet-stream', size: 100 }),
    /Unsupported extension/,
  )
  assert.match(validateImageFile({ name: 'bad.png', type: 'image/webp', size: 100 }), /Unsupported MIME type/)
  assert.match(validateImageFile({ name: 'empty.png', type: 'image/png', size: 0 }), /empty/)
  assert.match(
    validateImageFile({ name: 'huge.png', type: 'image/png', size: MAX_FILE_SIZE + 1 }),
    /10 MB size limit/,
  )
  assert.equal(getExtension('photo.JPEG'), 'jpeg')
})

test('formatTuple and formatRegisteredViewsSummary preserve honest values without fabrication', () => {
  assert.equal(formatTuple([1, 2.5, 0.125]), '1.000 × 2.500 × 0.125')
  assert.equal(formatTuple(null), '—')
  assert.equal(
    formatRegisteredViewsSummary({ source_image_count: 6, registered_image_count: 4 }),
    '4 / 6',
  )
  assert.equal(
    formatRegisteredViewsSummary({ source_image_count: 6, registered_image_count: 0 }),
    '0 / 6',
  )
  assert.equal(
    formatRegisteredViewsSummary({ source_image_count: 6, registered_image_count: null }),
    'Not reported',
  )
  assert.equal(classifyArtifactBadge('sparse_point_cloud'), 'sparse_cloud')
  assert.equal(classifyArtifactBadge('dense_point_cloud_raw'), 'dense_raw')
  assert.equal(classifyArtifactBadge('dense_point_cloud_filtered'), 'dense_filtered')
  assert.equal(classifyArtifactBadge('surface_mesh'), 'surface_mesh')
  assert.equal(classifyArtifactBadge('calibrated_model'), 'calibrated_model')
  assert.equal(classifyArtifactBadge('synthetic_fixture'), 'synthetic_fixture')
  assert.equal(
    formatDataOriginLabel({ data_origin: 'synthetic_test_fixture' }, { mode: 'multi_view_photogrammetry' }),
    'Synthetic Test Fixture',
  )
  assert.equal(
    formatDataOriginLabel({ data_origin: 'real_photogrammetry' }, { mode: 'multi_view_photogrammetry' }),
    'Real Photogrammetry',
  )
})

test('ReconstructionSection wires real backend multi-view, dense filtering, and surface mesh endpoints', () => {
  const sectionSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/ReconstructionSection.jsx'),
    'utf8',
  )
  const apiSrc = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')

  assert.match(apiSrc, /\/api\/reconstructions\/capabilities/)
  assert.match(apiSrc, /\/api\/reconstructions\/\$\{reconstructionId\}\/intermediates/)
  assert.match(apiSrc, /\/api\/reconstructions\/\$\{reconstructionId\}\/surface-mesh/)
  assert.match(apiSrc, /\/api\/reconstructions\/\$\{reconstructionId\}\/calibrate/)
  assert.match(apiSrc, /\/api\/reconstructions\/\$\{reconstructionId\}\/validate/)
  assert.match(apiSrc, /\/api\/reconstructions\/fixtures\/ply/)
  assert.match(sectionSrc, /Source Images/)
  assert.match(sectionSrc, /Registered Images/)
  assert.match(sectionSrc, /Scale Calibration/)
  assert.match(sectionSrc, /synthetic_test_fixture/)
  assert.match(sectionSrc, /Clean Intermediates/)
  assert.match(sectionSrc, /Sparse \/ Dense \/ Mesh Artifacts/)
  assert.match(sectionSrc, /Point Cloud Processing/)
  assert.match(sectionSrc, /Surface Mesh Validation/)
  assert.match(sectionSrc, /Scale Calibration \(Physical Reference\)/)
  assert.match(sectionSrc, /Reconstruction Quality &amp; Telemetry/)
  assert.match(sectionSrc, /Load Synthetic Dense Cloud/)

  const validationSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/GeometryValidationSection.jsx'),
    'utf8',
  )
  assert.match(validationSrc, /Engineering Geometry Validation/)
  assert.match(validationSrc, /Run Geometry Validation/)
  assert.match(validationSrc, /Dimensional Comparison/)
  assert.match(validationSrc, /validation-report\.pdf/)
})
