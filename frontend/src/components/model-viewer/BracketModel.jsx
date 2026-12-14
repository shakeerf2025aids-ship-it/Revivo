import { useMemo } from 'react'
import { Path, Shape } from 'three'

function createLugShape() {
  const shape = new Shape()
  shape.moveTo(-0.54, 0)
  shape.lineTo(-0.54, 1.12)
  shape.absarc(0, 1.12, 0.54, Math.PI, 0, true)
  shape.lineTo(0.54, 0)
  shape.closePath()

  const hole = new Path()
  hole.absellipse(0, 1.12, 0.23, 0.23, 0, Math.PI * 2, false)
  shape.holes.push(hole)
  return shape
}

function MountingHole({ position }) {
  return (
    <group position={position}>
      <mesh position={[0, 0.006, 0]}>
        <cylinderGeometry args={[0.105, 0.105, 0.014, 28]} />
        <meshStandardMaterial color="#071116" metalness={0.25} roughness={0.76} />
      </mesh>
      <mesh position={[0, 0.014, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[0.112, 0.025, 8, 28]} />
        <meshStandardMaterial color="#657f8b" metalness={0.78} roughness={0.3} />
      </mesh>
    </group>
  )
}

export default function BracketModel({ redesigned = false }) {
  const lugShape = useMemo(createLugShape, [])
  const metalColor = redesigned ? '#B7CDD4' : '#9FB7C3'

  return (
    <group rotation={[0, -0.16, 0]}>
      <mesh position={[0, 0.11, 0]} castShadow receiveShadow>
        <boxGeometry args={[3.2, 0.22, 1.8]} />
        <meshStandardMaterial
          color={metalColor}
          metalness={0.72}
          roughness={0.3}
        />
      </mesh>

      <mesh
        castShadow
        position={[0, 0.215, -0.56]}
        receiveShadow
      >
        <extrudeGeometry
          args={[
            lugShape,
            {
              bevelEnabled: true,
              bevelSegments: 2,
              bevelSize: 0.035,
              bevelThickness: 0.035,
              depth: 0.19,
              steps: 1,
            },
          ]}
        />
        <meshStandardMaterial
          color={metalColor}
          metalness={0.74}
          roughness={0.27}
        />
      </mesh>

      {redesigned && (
        <group>
          <mesh
            castShadow
            position={[-0.5, 0.61, -0.35]}
            receiveShadow
            rotation={[0, 0, -0.53]}
          >
            <boxGeometry args={[0.15, 0.96, 0.22]} />
            <meshStandardMaterial color="#91ADB9" metalness={0.72} roughness={0.3} />
          </mesh>
          <mesh
            castShadow
            position={[0.5, 0.61, -0.35]}
            receiveShadow
            rotation={[0, 0, 0.53]}
          >
            <boxGeometry args={[0.15, 0.96, 0.22]} />
            <meshStandardMaterial color="#C6D9E0" metalness={0.72} roughness={0.3} />
          </mesh>
        </group>
      )}

      <MountingHole position={[-1.08, 0.221, -0.49]} />
      <MountingHole position={[1.08, 0.221, -0.49]} />
      <MountingHole position={[-1.08, 0.221, 0.49]} />
      <MountingHole position={[1.08, 0.221, 0.49]} />
    </group>
  )
}
