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
    const rawThickness = positive(assumptions?.thickness_units, 0.14)
    const scale = 3.2 / Math.max(base, height, width)
    return {
      base: base * scale,
      height: height * scale,
      width: width * scale,
      thickness: Math.min(rawThickness * scale, Math.min(base, height, width) * scale * 0.45),
    }
  }, [assumptions])
  const color = redesigned ? '#B7CDD4' : '#9FB7C3'
  return (
    <group>
      <mesh position={[0, d.thickness / 2, 0]} castShadow receiveShadow>
        <boxGeometry args={[d.base, d.thickness, d.width]} />
        <meshStandardMaterial color={color} metalness={0.72} roughness={0.3} />
      </mesh>
      <mesh position={[0, d.height / 2, -d.width / 2 + d.thickness / 2]} castShadow receiveShadow>
        <boxGeometry args={[d.base, Math.max(d.height - d.thickness, d.thickness * 0.1), d.thickness]} />
        <meshStandardMaterial color={color} metalness={0.74} roughness={0.27} />
      </mesh>
    </group>
  )
}
