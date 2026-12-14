import { useMemo } from 'react'
import { ExtrudeGeometry, Path, Shape } from 'three'

function positive(value, fallback) {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback
}

function createPerforatedPlate(width, height, holeCenters, diameter, depth) {
  const shape = new Shape()
  shape.moveTo(0, 0)
  shape.lineTo(width, 0)
  shape.lineTo(width, height)
  shape.lineTo(0, height)
  shape.closePath()
  for (const [x, y] of holeCenters) {
    const hole = new Path()
    hole.absellipse(x, y, diameter / 2, diameter / 2, 0, Math.PI * 2, true, 0)
    shape.holes.push(hole)
  }
  return new ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 48 })
}

const DEFAULT_ILLUSTRATIVE_SPEC = {
  base_length: 1.6,
  flange_height: 1.0,
  width: 0.9,
  thickness: 0.14,
  hole_diameter: 0.12,
  base_hole_centers: [
    [0.28, 0.45],
    [1.32, 0.45],
  ],
  upright_hole_center: [0.8, 0.6732],
}

export default function BracketModel({ redesigned = false, geometrySpec = null }) {
  const model = useMemo(() => {
    const active = geometrySpec?.profile_type === 'l_bracket' ? geometrySpec : DEFAULT_ILLUSTRATIVE_SPEC
    const base = positive(active.base_length, DEFAULT_ILLUSTRATIVE_SPEC.base_length)
    const height = positive(active.flange_height, DEFAULT_ILLUSTRATIVE_SPEC.flange_height)
    const width = positive(active.width, DEFAULT_ILLUSTRATIVE_SPEC.width)
    const thickness = positive(active.thickness, DEFAULT_ILLUSTRATIVE_SPEC.thickness)
    const holeDiameter = positive(active.hole_diameter, DEFAULT_ILLUSTRATIVE_SPEC.hole_diameter)
    const scale = 3.2 / Math.max(base, height, width)
    const b = base * scale
    const h = height * scale
    const w = width * scale
    const t = thickness * scale
    const d = holeDiameter * scale

    const baseCenters = Array.isArray(active.base_hole_centers)
      ? active.base_hole_centers
          .filter((pair) => Array.isArray(pair) && pair.length >= 2)
          .map(([x, z]) => [Number(x) * scale, Number(z) * scale])
      : []

    const flangeCenters =
      Array.isArray(active.upright_hole_center) && active.upright_hole_center.length >= 2
        ? [[Number(active.upright_hole_center[0]) * scale, Number(active.upright_hole_center[1]) * scale]]
        : []

    const baseGeometry = createPerforatedPlate(b, w, baseCenters, d, t)
    const flangeGeometry = createPerforatedPlate(b, Math.max(h - t, 0.01), flangeCenters, d, t)
    baseGeometry.rotateX(Math.PI / 2)
    return { b, h, w, t, baseGeometry, flangeGeometry }
  }, [geometrySpec])
  const color = redesigned ? '#B7CDD4' : '#9FB7C3'

  return (
    <group>
      {/* Perforated extrusion matches the base plate and through-hole axes in cad_service.py. */}
      <mesh geometry={model.baseGeometry} position={[0, model.t, 0]} castShadow receiveShadow>
        <meshStandardMaterial color={color} metalness={0.72} roughness={0.3} side={2} />
      </mesh>
      {/* Upright plate has one through-hole normal to its broad face. */}
      <mesh geometry={model.flangeGeometry} position={[0, model.t, 0]} castShadow receiveShadow>
        <meshStandardMaterial color={color} metalness={0.74} roughness={0.27} side={2} />
      </mesh>
    </group>
  )
}
