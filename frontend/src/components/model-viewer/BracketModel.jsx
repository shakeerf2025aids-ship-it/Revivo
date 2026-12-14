import { useMemo } from 'react'

function positive(value, fallback) {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback
}

export default function BracketModel({ redesigned = false, assumptions = null }) {
  const d = useMemo(() => {
    const base = positive(assumptions?.base_length_units, 1.6)
    const height = positive(assumptions?.flange_height_units, 1.0)
    const width = positive(assumptions?.width_units, 0.9)
    const thickness = positive(assumptions?.thickness_units, 0.14)
    // Uniform display scaling preserves the exact proportions used by the SCAD source.
    const scale = 3.2 / Math.max(base, height, width)
    return {
      base: base * scale,
      height: height * scale,
      width: width * scale,
      thickness: thickness * scale,
    }
  }, [assumptions])
  const color = redesigned ? '#B7CDD4' : '#9FB7C3'

  return (
    <group>
      {/* Matches cube([base_length, thickness, width], center=false) in cad_service.py. */}
      <mesh position={[d.base / 2, d.thickness / 2, d.width / 2]} castShadow receiveShadow>
        <boxGeometry args={[d.base, d.thickness, d.width]} />
        <meshStandardMaterial color={color} metalness={0.72} roughness={0.3} />
      </mesh>
      {/* Matches translate([0, thickness, 0]) and the upright SCAD cube. */}
      <mesh
        position={[d.base / 2, (d.height + d.thickness) / 2, d.thickness / 2]}
        castShadow
        receiveShadow
      >
        <boxGeometry args={[d.base, Math.max(d.height - d.thickness, 0.001), d.thickness]} />
        <meshStandardMaterial color={color} metalness={0.74} roughness={0.27} />
      </mesh>
    </group>
  )
}
