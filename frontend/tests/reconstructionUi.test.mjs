import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

import {
  MAX_FILE_SIZE,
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
})

test('ReconstructionSection wires real backend multi-view endpoints and required metadata fields', () => {
  const sectionSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/ReconstructionSection.jsx'),
    'utf8',
  )
  const apiSrc = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')

  assert.match(apiSrc, /\/api\/reconstructions\/capabilities/)
  assert.match(apiSrc, /\/api\/reconstructions\/\$\{reconstructionId\}\/intermediates/)
  assert.match(apiSrc, /\/api\/reconstructions\/fixtures\/ply/)
  assert.match(sectionSrc, /Source Images/)
  assert.match(sectionSrc, /Registered Images/)
  assert.match(sectionSrc, /Scale Calibration/)
  assert.match(sectionSrc, /synthetic_test_fixture/)
  assert.match(sectionSrc, /Clean Intermediates/)
})
