import { useMemo } from 'react'
import { CircleGeometry, ExtrudeGeometry, Path, Shape } from 'three'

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

export default function BracketModel({ redesigned = false, assumptions = null }) {
  const model = useMemo(() => {
    const base = positive(assumptions?.base_length_units, 1.6)
    const height = positive(assumptions?.flange_height_units, 1.0)
    const width = positive(assumptions?.width_units, 0.9)
    const thickness = positive(assumptions?.thickness_units, 0.14)
    const holeDiameter = positive(assumptions?.mount_hole_diameter_units, 0.12)
    const holeOffset = positive(assumptions?.mount_hole_edge_offset_units, 0.22)
    const scale = 3.2 / Math.max(base, height, width)
    const b = base * scale
    const h = height * scale
    const w = width * scale
    const t = thickness * scale
    const d = holeDiameter * scale
    const offset = holeOffset * scale
    const fits = base > 2 * holeOffset + holeDiameter && width > holeDiameter && height > holeDiameter
    const baseCenters = fits
      ? [[offset + d / 2, w / 2], [b - offset - d / 2, w / 2]]
      : []
    const flangeCenters = fits ? [[b / 2, (h - t) * 0.62]] : []
    const baseGeometry = createPerforatedPlate(b, w, baseCenters, d, t)
    const flangeGeometry = createPerforatedPlate(b, h - t, flangeCenters, d, t)
    baseGeometry.rotateX(Math.PI / 2)
    return { b, h, w, t, baseGeometry, flangeGeometry, holesFit: fits }
  }, [assumptions])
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
