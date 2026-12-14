import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

import {
  MAX_FILE_SIZE,
  classifyArtifactBadge,
  deriveCadValidationUiState,
  deriveFeaReadinessUiState,
  formatDataOriginLabel,
  formatRegisteredViewsSummary,
  formatTuple,
  getCadBadgeTone,
  getExtension,
  getFeaStatusTone,
  validateImageFile,
} from '../src/utils/reconstructionHelpers.js'
import {
  matchesMeshIdentity,
  matchesSavedSelection,
  meshRequestIsCurrent,
  validateMeshNodeIds,
  validateRegionIds,
} from '../src/utils/feaMeshSelection.js'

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

test('CAD validation helpers and UI state cover PASS, WARNING, FAILED, NOT_AVAILABLE, and downloads', () => {
  assert.equal(getCadBadgeTone('PASS'), 'saved')
  assert.equal(getCadBadgeTone('WARNING'), 'unsaved')
  assert.equal(getCadBadgeTone('FAILED'), 'failed')
  assert.equal(getCadBadgeTone('NOT_AVAILABLE'), 'pending')

  const baseRecon = {
    reconstruction_id: 'abc12345',
    status: 'completed',
    mode: 'single_image_approx',
    editable_assumptions: { profile_type: 'l_bracket' },
  }

  const missingOpenScad = deriveCadValidationUiState({
    reconstruction: baseRecon,
    capabilities: {
      openscad_available: false,
      openscad_install_hint: 'Install OpenSCAD CLI.',
    },
  })
  assert.equal(missingOpenScad.openscadStatusLabel, 'NOT_AVAILABLE')
  assert.equal(missingOpenScad.renderingStatus, 'NOT_AVAILABLE')
  assert.equal(missingOpenScad.canDownloadScad, true)
  assert.equal(missingOpenScad.canDownloadStl, false)
  assert.match(missingOpenScad.openscadInstallHint, /Install OpenSCAD/)

  const failedRender = deriveCadValidationUiState({
    reconstruction: {
      ...baseRecon,
      cad_report: {
        openscad_available: true,
        rendering_status: 'FAILED',
        stl_export_status: 'FAILED',
        geometry_validation_status: 'FAILED',
      },
    },
    capabilities: { openscad_available: true },
  })
  assert.equal(failedRender.renderingStatus, 'FAILED')
  assert.equal(failedRender.canDownloadStl, false)

  const passedRender = deriveCadValidationUiState({
    reconstruction: {
      ...baseRecon,
      cad_report: {
        openscad_available: true,
        rendering_status: 'PASS',
        stl_export_status: 'PASS',
        geometry_validation_status: 'PASS',
      },
    },
    capabilities: { openscad_available: true },
  })
  assert.equal(passedRender.openscadStatusLabel, 'PASS')
  assert.equal(passedRender.geometryValidationStatus, 'PASS')
  assert.equal(passedRender.canDownloadStl, true)
  assert.equal(passedRender.canDownloadScad, true)
})

test('CAD validation panel, Three.js bracket model, and single-canonical API routes are wired cleanly', () => {
  const apiSrc = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')
  const sectionSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/ReconstructionSection.jsx'),
    'utf8',
  )
  const cadPanelSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/CadValidationSection.jsx'),
    'utf8',
  )
  const bracketSrc = readFileSync(
    path.join(frontendRoot, 'src/components/model-viewer/BracketModel.jsx'),
    'utf8',
  )

  assert.match(apiSrc, /\/api\/reconstructions\/cad-spec/)
  assert.match(apiSrc, /\/cad-render/)
  assert.match(apiSrc, /\/cad-stl/)
  assert.doesNotMatch(sectionSrc, /getMountingHoleValidation/)
  assert.match(sectionSrc, /fetchCanonicalBracketSpec/)
  assert.match(bracketSrc, /geometrySpec/)
  assert.match(bracketSrc, /base_hole_centers/)
  assert.match(bracketSrc, /upright_hole_center/)
  assert.match(cadPanelSrc, /OpenSCAD availability/)
  assert.match(cadPanelSrc, /Rendering status/)
  assert.match(cadPanelSrc, /STL export status/)
  assert.match(cadPanelSrc, /Geometry validation/)
  assert.match(cadPanelSrc, /Expected Bounding Box/)
  assert.match(cadPanelSrc, /Actual Bounding Box/)
  assert.match(cadPanelSrc, /Dimension Deviations/)
  assert.match(cadPanelSrc, /Download STL/)
  assert.match(cadPanelSrc, /Download SCAD/)
  assert.match(cadPanelSrc, /Not manufacturing-ready/)
})

test('FEA engineering readiness UI helpers cover NOT_AVAILABLE, NOT_READY, GENERATED, and VALIDATED states', () => {
  assert.equal(getFeaStatusTone('VALIDATED'), 'saved')
  assert.equal(getFeaStatusTone('GENERATED'), 'unsaved')
  assert.equal(getFeaStatusTone('FAILED'), 'failed')
  assert.equal(getFeaStatusTone('NOT_AVAILABLE'), 'pending')
  assert.equal(getFeaStatusTone('NOT_READY'), 'pending')

  const rec = { reconstruction_id: 'abc12345', status: 'completed' }
  const unavail = deriveFeaReadinessUiState({
    readiness: null,
    mesherCaps: { available: false, error: 'Gmsh missing' },
    reconstruction: rec,
  })
  assert.equal(unavail.mesherAvailable, false)
  assert.equal(unavail.overallStatus, 'NOT_AVAILABLE')

  const validated = deriveFeaReadinessUiState({
    readiness: {
      status: 'VALIDATED',
      mesher_available: true,
      mesher_version: '4.13.1',
      tetrahedral_mesh_generation_status: 'VALIDATED',
      tetrahedral_mesh_validation_status: 'VALIDATED',
      node_count: 140,
      tetrahedron_count: 420,
      connected_volume_regions: 1,
      blockers: [],
      warnings: [],
    },
    mesherCaps: { available: true, version: '4.13.1' },
    reconstruction: rec,
  })
  assert.equal(validated.overallStatus, 'VALIDATED')
  assert.equal(validated.nodeCount, 140)
  assert.equal(validated.tetrahedronCount, 420)

  const feaPanelSrc = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAPreflightSection.jsx'),
    'utf8',
  )
  const apiSrc = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')
  assert.match(apiSrc, /\/api\/fea\/readiness\//)
  assert.match(apiSrc, /\/api\/fea\/solve\//)
  assert.match(feaPanelSrc, /Mesher availability \(Gmsh\)/)
  assert.match(feaPanelSrc, /Mesh generation state/)
  assert.match(feaPanelSrc, /Mesh validation state/)
  assert.match(feaPanelSrc, /Node count/)
  assert.match(feaPanelSrc, /Tetrahedron count/)
  assert.match(feaPanelSrc, /Quality Warnings/)
  assert.match(feaPanelSrc, /Engineering Readiness Blockers/)
  assert.match(feaPanelSrc, /Structural safety: NOT VERIFIED/)
  assert.match(feaPanelSrc, /Run Linear Static Solver \(Blocked\)/)
  assert.match(feaPanelSrc, /Solver execution remains blocked/)
  assert.match(feaPanelSrc, /FEABoundaryMappingReview/)
  assert.doesNotMatch(feaPanelSrc, /runFEASolver/)
})

test('FEA physical boundary mapping stays hash-bound, auditable, and explicitly reviewed', () => {
  const component = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEABoundaryMappingReview.jsx'),
    'utf8',
  )
  const api = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')
  assert.match(component, /expected_region_revision/)
  assert.match(component, /expected_mapping_revision/)
  assert.match(component, /confirm_mapping_accuracy/)
  assert.match(component, /confirm_independent_review/)
  assert.match(component, /reviewer is unauthenticated/)
  assert.match(component, /currentIdentityRef\.current === requestedIdentity/)
  assert.match(component, /regionSelection\.msh_sha256 === readiness\.msh_sha256/)
  assert.match(api, /\/api\/fea\/boundary-mapping\/\$\{reconstructionId\}\/approve/)
  assert.match(api, /\/api\/fea\/boundary-mapping\/\$\{reconstructionId\}\/history/)
})

test('FEA preflight workspace collects explicit material and load inputs without claiming simulation results', () => {
  const component = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAPreflightSection.jsx'),
    'utf8',
  )
  const assistant = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/AssistantPanel.jsx'),
    'utf8',
  )
  const api = readFileSync(path.join(frontendRoot, 'src/services/api.js'), 'utf8')
  assert.match(component, /Material properties/)
  assert.match(component, /Elastic modulus \(MPa\)/)
  assert.match(component, /Yield strength \(MPa\)/)
  assert.match(component, /Applied force \(N\)/)
  assert.match(component, /Support \/ constraint description/)
  assert.match(component, /Structural safety: NOT VERIFIED/)
  assert.match(component, /Solver execution: Not run/)
  assert.match(assistant, /<FEAPreflightSection[\s\S]*reconstruction=\{reconstruction\}/)
  assert.match(api, /\/api\/fea\/capabilities/)
  assert.match(api, /\/api\/fea\/preflight/)
})


test('FEA mesh picker renders only exterior tetrahedral faces and preserves selectable original node IDs', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  assert.match(picker, /faceCounts\.set\(key, \(faceCounts\.get\(key\) \|\| 0\) \+ 1\)/)
  assert.match(picker, /filter\(\(\[, count\]\) => count === 1\)/)
  assert.match(picker, /surfaceGeometry/)
  assert.match(picker, /preview\.node_ids\[event\.index\]/)
  assert.match(picker, /mesh node points only, not physical faces/i)
})


test('FEA mesh picker does not dispose stable mesh geometry when selection overlays update', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  assert.match(picker, /geometry\.surfaceGeometry\.dispose\(\)[\s\S]*?geometry\.lineGeometry\.dispose\(\)[\s\S]*?geometry\.pointGeometry\.dispose\(\)[\s\S]*?\}, \[geometry\]\)/)
  assert.match(picker, /loadGeometry\.dispose\(\)[\s\S]*?supportGeometry\.dispose\(\)[\s\S]*?\}, \[loadGeometry, supportGeometry\]\)/)
  assert.match(picker, /geometry=\{geometry\.pointGeometry\} onClick=/)
})


test('FEA mesh picker ignores stale preview and region responses after mesh identity changes', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  assert.match(picker, /const previewRequestRef = useRef\(0\)/)
  assert.match(picker, /const requestId = \+\+previewRequestRef\.current/)
  assert.match(picker, /if \(!isCurrentRequest\(\)\) return/)
  assert.match(picker, /return \(\) => \{\s*previewRequestRef\.current \+= 1\s*saveRequestRef\.current \+= 1\s*\}/)
})


test('FEA mesh picker supports selecting a nearest original node by clicking the visible surface', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  assert.match(picker, /boundaryFaces, boundaryFaceCount/)
  assert.match(picker, /geometry\.boundaryFaces\[event\.faceIndex\]/)
  assert.match(picker, /event\.point\.x - point\[0\]/)
  assert.match(picker, /onNodeClick\(preview\.node_ids\[nearest\.index\]\)/)
})


test('FEA mesh picker exposes a pre-save region review with separate IDs and clear actions', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  assert.match(picker, /Selection review/)
  assert.match(picker, /Load region: \{loadIds\.length\}/)
  assert.match(picker, /Support region: \{supportIds\.length\}/)
  assert.match(picker, /Load IDs:/)
  assert.match(picker, /Support IDs:/)
  assert.match(picker, /Clear load/)
  assert.match(picker, /Clear support/)
  assert.match(picker, /function clearRegion\(region\)[\s\S]*?onSelectionChange\?\.\(null\)/)
  assert.match(picker, /do not establish physically correct boundary conditions/)
})


test('FEA mesh picker validates restored and submitted regions against current mesh IDs', () => {
  const picker = readFileSync(
    path.join(frontendRoot, 'src/components/workspace/FEAMeshRegionPicker.jsx'),
    'utf8',
  )
  const validation = readFileSync(
    path.join(frontendRoot, 'src/utils/feaMeshSelection.js'),
    'utf8',
  )
  assert.match(validation, /export function validateRegionIds/)
  assert.match(picker, /Existing saved regions were not loaded/)
  assert.match(picker, /const validationError = validateRegionIds\(loadIds, supportIds, preview\)/)
  assert.match(validation, /not present in the current mesh/)
  assert.match(validation, /duplicate node IDs/)
  assert.match(validation, /must not contain the same node IDs/)
})

test('FEA mesh identity and region helpers reject stale, unsafe, duplicate, and overlapping node data', () => {
  const identity = {
    reconstructionId: 'reconstruction-a',
    mshSha256: 'a'.repeat(64),
    sourceStlSha256: 'b'.repeat(64),
  }
  const preview = {
    reconstruction_id: identity.reconstructionId,
    msh_sha256: identity.mshSha256,
    source_stl_sha256: identity.sourceStlSha256,
    node_ids: [10, 30, 50, 90],
  }
  assert.equal(matchesMeshIdentity(preview, identity), true)
  assert.equal(matchesMeshIdentity({ ...preview, reconstruction_id: 'reconstruction-b' }, identity), false)
  assert.equal(matchesMeshIdentity({ ...preview, msh_sha256: 'c'.repeat(64) }, identity), false)
  assert.equal(matchesMeshIdentity({ ...preview, source_stl_sha256: 'c'.repeat(64) }, identity), false)
  assert.equal(validateMeshNodeIds(preview.node_ids), '')
  assert.match(validateMeshNodeIds([10, 30, 30, 90]), /duplicate/)
  assert.match(validateMeshNodeIds([10, 30, Number.MAX_SAFE_INTEGER + 1, 90]), /invalid/)
  assert.match(validateRegionIds([10], [30], preview), /^$/)
  assert.match(validateRegionIds([], [30], preview), /at least one node/)
  assert.match(validateRegionIds([999], [30], preview), /not present/)
  assert.match(validateRegionIds([10, 10], [30], preview), /duplicate/)
  assert.match(validateRegionIds([10], [10], preview), /same node IDs/)
  assert.equal(
    matchesSavedSelection(
      { ...preview, load_node_ids: [10], support_node_ids: [30] },
      identity,
      [10],
      [30],
    ),
    true,
  )
  assert.equal(
    matchesSavedSelection(
      { ...preview, load_node_ids: [10], support_node_ids: [30] },
      identity,
      [30],
      [10],
    ),
    false,
  )
  assert.equal(meshRequestIsCurrent(3, 3, 'identity-a', 'identity-a'), true)
  assert.equal(meshRequestIsCurrent(3, 4, 'identity-a', 'identity-a'), false)
  assert.equal(meshRequestIsCurrent(3, 3, 'identity-a', 'identity-b'), false)
})
