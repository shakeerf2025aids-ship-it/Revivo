import { useEffect, useRef, useState } from 'react'
import { Canvas } from '@react-three/fiber'
import {
  GizmoHelper,
  GizmoViewport,
  Grid,
  OrbitControls,
} from '@react-three/drei'
import {
  Box3,
  Mesh,
  MeshStandardMaterial,
  Points,
  PointsMaterial,
  Vector3,
} from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { PLYLoader } from 'three/examples/jsm/loaders/PLYLoader.js'
import { getApiUrl } from '../../services/api'
import BracketModel from './BracketModel'
import ViewerControls from './ViewerControls'

const cameraViews = {
  front: [0, 1.8, 5.4],
  isometric: [3.7, 3.1, 4.5],
  top: [0, 6.2, 0.02],
}

function fitObjectInViewport(object3d) {
  const box = new Box3().setFromObject(object3d)
  if (box.isEmpty()) {
    throw new Error('Geometry bounding box is empty.')
  }
  const center = new Vector3()
  const size = new Vector3()
  box.getCenter(center)
  box.getSize(size)

  if (![size.x, size.y, size.z, center.x, center.y, center.z].every(Number.isFinite)) {
    throw new Error('Geometry contains non-finite coordinates.')
  }

  const maxDim = Math.max(size.x, size.y, size.z)
  const displayScale = maxDim > 3.5 ? 2.4 / maxDim : maxDim > 0 && maxDim < 0.4 ? 1.5 / maxDim : 1.0
  object3d.scale.multiplyScalar(displayScale)

  const scaledBox = new Box3().setFromObject(object3d)
  const scaledCenter = new Vector3()
  scaledBox.getCenter(scaledCenter)
  object3d.position.set(-scaledCenter.x, -scaledBox.min.y, -scaledCenter.z)
}

function ReconstructedGlbMesh({ modelUrl, onLoadStatus }) {
  const [sceneObject, setSceneObject] = useState(null)

  useEffect(() => {
    if (!modelUrl) {
      setSceneObject(null)
      return undefined
    }

    let cancelled = false
    const loader = new GLTFLoader()
    onLoadStatus?.({ loading: true, error: '' })

    loader.load(
      modelUrl,
      (gltf) => {
        if (cancelled) return
        try {
          const root = gltf.scene
          let meshCount = 0
          root.traverse((child) => {
            if (child.isMesh) {
              meshCount += 1
              child.castShadow = true
              child.receiveShadow = true
              if (!child.material) {
                child.material = new MeshStandardMaterial({
                  color: '#9FB7C3',
                  metalness: 0.68,
                  roughness: 0.34,
                })
              }
            }
          })
          if (meshCount === 0) {
            throw new Error('GLB file contains no renderable triangle meshes.')
          }
          fitObjectInViewport(root)
          setSceneObject(root)
          onLoadStatus?.({ loading: false, error: '' })
        } catch (err) {
          setSceneObject(null)
          onLoadStatus?.({
            loading: false,
            error: err instanceof Error ? err.message : 'Invalid GLB geometry.',
          })
        }
      },
      undefined,
      (error) => {
        if (cancelled) return
        setSceneObject(null)
        onLoadStatus?.({
          loading: false,
          error:
            error instanceof Error
              ? `Failed to load reconstructed GLB mesh: ${error.message}`
              : 'Failed to load reconstructed GLB mesh.',
        })
      },
    )

    return () => {
      cancelled = true
    }
  }, [modelUrl, onLoadStatus])

  if (!sceneObject) return null
  return <primitive object={sceneObject} />
}

function ReconstructedPlyPointCloud({ modelUrl, onLoadStatus }) {
  const [plyObject, setPlyObject] = useState(null)

  useEffect(() => {
    if (!modelUrl) {
      setPlyObject(null)
      return undefined
    }

    let cancelled = false
    const loader = new PLYLoader()
    onLoadStatus?.({ loading: true, error: '' })

    loader.load(
      modelUrl,
      (geometry) => {
        if (cancelled) return
        try {
          const posAttr = geometry.getAttribute('position')
          if (!posAttr || posAttr.count === 0) {
            throw new Error('PLY file is corrupted or contains no valid 3D vertices.')
          }

          geometry.computeBoundingBox()
          const hasFaces = geometry.index !== null && geometry.index.count > 0
          let obj
          if (hasFaces) {
            geometry.computeVertexNormals()
            obj = new Mesh(
              geometry,
              new MeshStandardMaterial({
                color: '#9FB7C3',
                metalness: 0.65,
                roughness: 0.35,
              }),
            )
            obj.castShadow = true
            obj.receiveShadow = true
          } else {
            const hasVertexColors = Boolean(geometry.getAttribute('color'))
            obj = new Points(
              geometry,
              new PointsMaterial({
                size: 0.065,
                vertexColors: hasVertexColors,
                color: hasVertexColors ? '#ffffff' : '#08d9c6',
              }),
            )
          }

          fitObjectInViewport(obj)
          const box = geometry.boundingBox
          const dims = box
            ? [
                Number((box.max.x - box.min.x).toFixed(4)),
                Number((box.max.y - box.min.y).toFixed(4)),
                Number((box.max.z - box.min.z).toFixed(4)),
              ]
            : null

          setPlyObject(obj)
          onLoadStatus?.({
            loading: false,
            error: '',
            parsedStats: {
              vertexCount: posAttr.count,
              faceCount: hasFaces ? Math.floor(geometry.index.count / 3) : 0,
              dimensions: dims,
              kind: hasFaces ? 'triangle_mesh' : 'point_cloud',
            },
          })
        } catch (err) {
          setPlyObject(null)
          onLoadStatus?.({
            loading: false,
            error: err instanceof Error ? err.message : 'Invalid PLY geometry.',
          })
        }
      },
      undefined,
      (error) => {
        if (cancelled) return
        setPlyObject(null)
        onLoadStatus?.({
          loading: false,
          error:
            error instanceof Error
              ? `Failed to load PLY geometry: ${error.message}`
              : 'Failed to load PLY geometry.',
        })
      },
    )

    return () => {
      cancelled = true
    }
  }, [modelUrl, onLoadStatus])

  if (!plyObject) return null
  return <primitive object={plyObject} />
}

export default function ModelViewer({
  axesEnabled = true,
  gridEnabled,
  label,
  onAxesToggle,
  onGridToggle,
  onNotice,
  reconstruction = null,
  redesigned = false,
  resetKey,
}) {
  const containerRef = useRef(null)
  const controlsRef = useRef(null)
  const [view, setView] = useState('isometric')
  const [loadStatus, setLoadStatus] = useState({ loading: false, error: '', parsedStats: null })

  const activeArtifact = !redesigned ? reconstruction?.selected_artifact || null : null
  const hasArtifactUrl = Boolean(activeArtifact?.download_url)

  const hasCompletedRecon =
    !redesigned &&
    reconstruction?.status === 'completed' &&
    Boolean(reconstruction?.model_file_url || reconstruction?.local_blob_url)

  const hasActiveModel = hasArtifactUrl || hasCompletedRecon
  const hasParametricConcept = Boolean(redesigned && reconstruction?.status === 'completed' && reconstruction?.mode === 'single_image_approx' && reconstruction?.editable_assumptions?.profile_type === 'l_bracket')

  const hasReconstructedGlb = hasArtifactUrl
    ? activeArtifact.model_format === 'glb'
    : hasCompletedRecon && reconstruction?.available_formats?.includes('glb')
  const hasReconstructedPly = hasArtifactUrl
    ? activeArtifact.model_format === 'ply'
    : hasCompletedRecon && !hasReconstructedGlb && reconstruction?.available_formats?.includes('ply')

  const isSyntheticFixture = Boolean(reconstruction?.is_synthetic_test_fixture)
  const isLocalPlyPreview = reconstruction?.mode === 'local_ply_preview'

  const modelUrl = hasArtifactUrl
    ? getApiUrl(activeArtifact.download_url)
    : hasReconstructedGlb
      ? getApiUrl(`/api/reconstructions/${reconstruction.reconstruction_id}/model?format=glb`)
      : hasReconstructedPly
        ? reconstruction?.local_blob_url ||
          getApiUrl(`/api/reconstructions/${reconstruction.reconstruction_id}/model?format=ply`)
        : ''

  function resetCamera() {
    controlsRef.current?.reset()
    setView('isometric')
  }

  function changeView(nextView) {
    const controls = controlsRef.current
    if (!controls || !cameraViews[nextView]) return

    controls.object.position.set(...cameraViews[nextView])
    controls.target.set(0, 0.75, 0)
    controls.update()
    setView(nextView)
  }

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement === containerRef.current) {
        await document.exitFullscreen()
      } else {
        await containerRef.current?.requestFullscreen()
      }
    } catch {
      onNotice('Fullscreen mode is unavailable in this browser.')
    }
  }

  useEffect(() => {
    resetCamera()
  }, [resetKey, modelUrl])

  useEffect(() => {
    if (!hasActiveModel) {
      setLoadStatus({ loading: false, error: '', parsedStats: null })
    }
  }, [hasActiveModel])

  const activeKind = activeArtifact?.artifact_kind || reconstruction?.reconstruction_stage
  const unitNote =
    reconstruction?.scale_calibration_status === 'calibrated'
      ? `${reconstruction.scale_calibration_status} · ${reconstruction.model_units}`
      : 'uncalibrated (arbitrary_model_units)'
  const subtitle = hasParametricConcept
    ? 'Parametric concept · assumption-based · not verified'
    : !hasActiveModel
      ? 'Illustrative · not to scale'
    : isLocalPlyPreview
      ? 'Local PLY preview · uncalibrated'
      : isSyntheticFixture
        ? activeKind === 'calibrated_model'
          ? `Synthetic fixture (${unitNote}) · not a product`
          : activeKind === 'surface_mesh'
            ? 'Synthetic fixture mesh · not a product'
            : 'Synthetic test PLY · not a product'
        : activeKind === 'calibrated_model'
          ? `Calibrated 3D model · ${unitNote}`
          : activeKind === 'surface_mesh'
            ? `Surface mesh · ${unitNote}`
            : activeKind === 'dense_point_cloud_raw'
              ? `Dense fused cloud (raw) · ${unitNote}`
              : activeKind === 'dense_point_cloud_filtered'
                ? `Dense cloud (filtered) · ${unitNote}`
                : activeKind === 'sparse_point_cloud' || reconstruction?.mode === 'multi_view_photogrammetry'
                  ? `Sparse point cloud · ${unitNote}`
                  : `Approximate mesh · ${unitNote}`

  const caption = hasParametricConcept
    ? 'PARAMETRIC L-BRACKET CONCEPT · USER ASSUMPTIONS · NOT MANUFACTURING-READY'
    : !hasActiveModel
      ? `${redesigned ? 'AI REDESIGNED DESIGN' : 'ORIGINAL DESIGN'} · SAMPLE MODEL`
    : isLocalPlyPreview
      ? `LOCAL PLY PREVIEW · UNCALIBRATED${loadStatus.parsedStats ? ` · ${loadStatus.parsedStats.vertexCount} VERTS / ${loadStatus.parsedStats.faceCount} FACES` : ''}`
      : isSyntheticFixture
        ? activeKind === 'calibrated_model'
          ? `SYNTHETIC TEST FIXTURE · CALIBRATED (${reconstruction.model_units.toUpperCase()}) · NOT A PRODUCT`
          : activeKind === 'surface_mesh'
            ? 'SYNTHETIC TEST FIXTURE · SURFACE MESH · NOT A PRODUCT'
            : 'SYNTHETIC TEST GEOMETRY · PLY · NOT A RECONSTRUCTED PRODUCT'
        : activeKind === 'calibrated_model'
          ? `CALIBRATED 3D GEOMETRY · ${reconstruction.model_units.toUpperCase()} · USER REFERENCE`
          : activeKind === 'surface_mesh'
            ? `RECONSTRUCTED SURFACE MESH · ${reconstruction.model_units.toUpperCase()} · ${reconstruction.scale_calibration_status.toUpperCase()}`
            : activeKind === 'dense_point_cloud_raw' || activeKind === 'dense_point_cloud_filtered'
              ? `DENSE POINT CLOUD · ${reconstruction.model_units.toUpperCase()} · ${reconstruction.scale_calibration_status.toUpperCase()}`
              : activeKind === 'sparse_point_cloud' || reconstruction?.mode === 'multi_view_photogrammetry'
                ? `SPARSE POINT CLOUD · ${reconstruction.model_units.toUpperCase()} · ${reconstruction.scale_calibration_status.toUpperCase()}`
                : `RECONSTRUCTED MESH · ${reconstruction.model_units.toUpperCase()} · ${reconstruction.scale_calibration_status.toUpperCase()}`

  return (
    <section
      aria-label={`${label} 3D viewport`}
      className="ws-viewer"
      ref={containerRef}
    >
      <header className="ws-viewer-header">
        <div className="ws-viewer-heading">
          <span
            aria-hidden="true"
            className={`ws-viewer-cube${redesigned ? ' is-redesigned' : ''}`}
          />
          <div>
            <h3>{label}</h3>
            <span>{subtitle}</span>
          </div>
        </div>
        <ViewerControls
          axesEnabled={axesEnabled}
          gridEnabled={gridEnabled}
          onAxesToggle={onAxesToggle}
          onFullscreen={toggleFullscreen}
          onGridToggle={onGridToggle}
          onReset={resetCamera}
          onViewChange={changeView}
          view={view}
        />
      </header>

      <div className="ws-canvas-wrap">
        <Canvas
          camera={{ fov: 40, position: cameraViews.isometric }}
          dpr={[1, 1.35]}
          gl={{ antialias: true, alpha: false }}
          shadows
        >
          <color attach="background" args={['#071116']} />
          <ambientLight intensity={0.65} />
          <directionalLight
            castShadow
            intensity={2.2}
            position={[4, 7, 5]}
            shadow-mapSize={[1024, 1024]}
          />
          <pointLight color="#11cdbc" intensity={20} position={[-3, 2, 2]} />
          <pointLight color="#8fc8ef" intensity={13} position={[3, 3, -3]} />
          {hasReconstructedGlb ? (
            <ReconstructedGlbMesh modelUrl={modelUrl} onLoadStatus={setLoadStatus} />
          ) : hasReconstructedPly ? (
            <ReconstructedPlyPointCloud modelUrl={modelUrl} onLoadStatus={setLoadStatus} />
          ) : (
            <BracketModel
              redesigned={redesigned}
              geometrySpec={hasParametricConcept ? reconstruction?.cad_geometry_spec || null : null}
            />
          )}
          {gridEnabled && (
            <Grid
              cellColor="#24434A"
              cellSize={0.5}
              cellThickness={0.55}
              fadeDistance={12}
              fadeStrength={2}
              infiniteGrid
              position={[0, -0.015, 0]}
              sectionColor="#087B76"
              sectionSize={2}
              sectionThickness={1}
            />
          )}
          {axesEnabled && <axesHelper args={[1.15]} position={[0, 0.01, 0]} />}
          <OrbitControls
            enableDamping
            enablePan
            enableRotate
            enableZoom
            maxDistance={15}
            minDistance={1.2}
            ref={controlsRef}
            target={[0, 0.75, 0]}
          />
          <GizmoHelper alignment="bottom-right" margin={[48, 48]}>
            <GizmoViewport
              axisColors={['#ed6876', '#53d591', '#53a8ef']}
              labelColor="#dce8eb"
            />
          </GizmoHelper>
        </Canvas>
        {(hasReconstructedGlb || hasReconstructedPly) && loadStatus.loading && (
          <span className="ws-viewer-status-overlay">Loading reconstructed geometry…</span>
        )}
        {(hasReconstructedGlb || hasReconstructedPly) && loadStatus.error && (
          <span className="ws-viewer-status-overlay is-error" role="alert">
            {loadStatus.error}
          </span>
        )}
        <span className="ws-viewer-caption">{caption}</span>
      </div>
    </section>
  )
}
