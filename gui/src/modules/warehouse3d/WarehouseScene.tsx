import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { type WarehouseLocation, zoneColor } from './data'

type Props = {
  locations: WarehouseLocation[]
  selectedId: string | null
  focusId?: string | null
  highlightedIds?: Set<string> | null
  onSelect: (id: string) => void
}

export default function WarehouseScene({ locations, selectedId, focusId, highlightedIds, onSelect }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const select = useRef(onSelect)
  select.current = onSelect
  const actions = useRef<{
    reset: (top?: boolean) => void
    zoom: (factor: number) => void
    select: (id: string | null) => void
    focus: (id: string) => void
    highlight: (ids: Set<string> | null) => void
  }>()
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const element = host.current
    if (!element || !locations.length) return
    setError(null)
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true })
    } catch {
      setError('3D rendering is unavailable in this browser. You can still select locations from the list.')
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.setClearColor('#f8fafc')
    renderer.domElement.setAttribute(
      'aria-label',
      'Warehouse 3D view. Drag to rotate, scroll to zoom, right-drag to pan. Use the location list to select a location.'
    )
    renderer.domElement.setAttribute('role', 'img')
    element.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    scene.add(new THREE.HemisphereLight(0xffffff, 0x64748b, 2.5))
    const light = new THREE.DirectionalLight(0xffffff, 3)
    light.position.set(4, 10, 3)
    scene.add(light)

    const bounds = new THREE.Box3()
    locations.forEach(loc => {
      bounds.expandByPoint(new THREE.Vector3(loc.x, loc.z, loc.y))
      bounds.expandByPoint(new THREE.Vector3(loc.x + loc.length, loc.z + loc.height, loc.y + loc.width))
    })
    const center = bounds.getCenter(new THREE.Vector3())
    const size = bounds.getSize(new THREE.Vector3())
    const radius = Math.max(size.length() / 2, 0.5)
    const camera = new THREE.PerspectiveCamera(45, 1, radius / 1000, radius * 100)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.copy(center)
    controls.maxPolarAngle = Math.PI / 2
    controls.minDistance = radius * 0.03
    controls.maxDistance = radius * 20
    const geometry = new THREE.BoxGeometry(1, 1, 1)
    const material = new THREE.MeshStandardMaterial({
      roughness: 0.8,
      metalness: 0,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    })
    const boxes = new THREE.InstancedMesh(geometry, material, locations.length)
    const fadedMaterial = new THREE.MeshStandardMaterial({
      color: '#cbd5e1',
      transparent: true,
      opacity: 0.12,
      depthWrite: false,
      roughness: 0.8,
    })
    const fadedBoxes = new THREE.InstancedMesh(geometry, fadedMaterial, locations.length)
    fadedBoxes.count = 0
    scene.add(fadedBoxes)
    const transforms: THREE.Matrix4[] = []
    let solidIndices = locations.map((_, index) => index)
    let fadedIndices: number[] = []
    const matrix = new THREE.Matrix4()
    locations.forEach((loc, index) => {
      matrix.compose(
        new THREE.Vector3(loc.x + loc.length / 2, loc.z + loc.height / 2, loc.y + loc.width / 2),
        new THREE.Quaternion(),
        new THREE.Vector3(loc.length, loc.height, loc.width)
      )
      boxes.setMatrixAt(index, matrix)
      transforms.push(matrix.clone())
      boxes.setColorAt(index, new THREE.Color(zoneColor(loc.zone)))
    })
    boxes.instanceMatrix.needsUpdate = true
    if (boxes.instanceColor) boxes.instanceColor.needsUpdate = true
    scene.add(boxes)
    // Batch all box edges into one draw call. Touching pallet positions must
    // remain distinguishable without shrinking their measured dimensions.
    const unitEdges = new THREE.EdgesGeometry(geometry)
    const unitPositions = unitEdges.getAttribute('position')
    const edgePositions = new Float32Array(locations.length * unitPositions.count * 3)
    const vertex = new THREE.Vector3()
    locations.forEach((_, index) => {
      boxes.getMatrixAt(index, matrix)
      for (let point = 0; point < unitPositions.count; point++) {
        vertex.fromBufferAttribute(unitPositions, point).applyMatrix4(matrix)
        vertex.toArray(edgePositions, (index * unitPositions.count + point) * 3)
      }
    })
    unitEdges.dispose()
    const edgeGeometry = new THREE.BufferGeometry()
    edgeGeometry.setAttribute('position', new THREE.BufferAttribute(edgePositions, 3))
    const edgeMaterial = new THREE.LineBasicMaterial({
      color: '#334155',
      transparent: true,
      opacity: 0.35,
      depthWrite: false,
    })
    scene.add(new THREE.LineSegments(edgeGeometry, edgeMaterial))
    const grid = new THREE.GridHelper(Math.max(size.x, size.z, 2) * 1.3, 20, '#cbd5e1', '#e2e8f0')
    grid.position.set(center.x, Math.min(0, bounds.min.y) - radius * 0.002, center.z)
    scene.add(grid)
    const outline = new THREE.Box3Helper(new THREE.Box3(), new THREE.Color('#f59e0b'))
    outline.visible = false
    scene.add(outline)
    const render = () => renderer.render(scene, camera)
    const reset = (top = false) => {
      controls.target.copy(center)
      const halfFov = THREE.MathUtils.degToRad(camera.fov / 2)
      const limitingFov = Math.min(halfFov, Math.atan(Math.tan(halfFov) * camera.aspect))
      const distance = (radius / Math.sin(limitingFov)) * 1.1
      camera.position
        .copy(center)
        .add(
          new THREE.Vector3(...((top ? [0, 1, 0.0001] : [1, 0.85, 1]) as [number, number, number]))
            .normalize()
            .multiplyScalar(distance)
        )
      controls.update()
      render()
    }
    actions.current = {
      reset,
      highlight: ids => {
        solidIndices = []
        fadedIndices = []
        locations.forEach((location, index) => {
          if (!ids || ids.has(location.id)) {
            boxes.setMatrixAt(solidIndices.length, transforms[index])
            boxes.setColorAt(solidIndices.length, new THREE.Color(zoneColor(location.zone)))
            solidIndices.push(index)
          } else {
            fadedBoxes.setMatrixAt(fadedIndices.length, transforms[index])
            fadedIndices.push(index)
          }
        })
        boxes.count = solidIndices.length
        fadedBoxes.count = fadedIndices.length
        boxes.instanceMatrix.needsUpdate = true
        fadedBoxes.instanceMatrix.needsUpdate = true
        if (boxes.instanceColor) boxes.instanceColor.needsUpdate = true
        boxes.computeBoundingSphere()
        fadedBoxes.computeBoundingSphere()
        edgeMaterial.opacity = ids ? 0.09 : 0.35
        render()
      },
      focus: id => {
        const loc = locations.find(item => item.id === id)
        if (!loc) return
        const direction = camera.position.clone().sub(controls.target).normalize()
        const distance = Math.max(Math.hypot(loc.length, loc.width, loc.height) * 3, radius * 0.15)
        controls.target.set(loc.x + loc.length / 2, loc.z + loc.height / 2, loc.y + loc.width / 2)
        camera.position.copy(controls.target).addScaledVector(direction, distance)
        controls.update()
        render()
      },
      zoom: factor => {
        const offset = camera.position.clone().sub(controls.target)
        offset.setLength(THREE.MathUtils.clamp(offset.length() * factor, controls.minDistance, controls.maxDistance))
        camera.position.copy(controls.target).add(offset)
        controls.update()
        render()
      },
      select: id => {
        const loc = locations.find(item => item.id === id)
        outline.visible = !!loc
        if (loc) {
          outline.box.set(
            new THREE.Vector3(loc.x, loc.z, loc.y),
            new THREE.Vector3(loc.x + loc.length, loc.z + loc.height, loc.y + loc.width)
          )
          outline.box.expandByScalar(radius * 0.001)
        }
        render()
      },
    }
    const resize = () => {
      const width = Math.max(element.clientWidth, 1)
      const height = Math.max(element.clientHeight, 1)
      renderer.setSize(width, height)
      camera.aspect = width / height
      camera.updateProjectionMatrix()
      render()
    }
    const observer = new ResizeObserver(resize)
    observer.observe(element)
    resize()
    reset()
    controls.addEventListener('change', render)
    const raycaster = new THREE.Raycaster()
    let down: { x: number; y: number } | null = null
    const pointerDown = (event: PointerEvent) => {
      down = event.button === 0 ? { x: event.clientX, y: event.clientY } : null
    }
    const pointerUp = (event: PointerEvent) => {
      if (!down || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5) return
      down = null
      const rect = renderer.domElement.getBoundingClientRect()
      raycaster.setFromCamera(
        new THREE.Vector2(
          ((event.clientX - rect.left) / rect.width) * 2 - 1,
          (-(event.clientY - rect.top) / rect.height) * 2 + 1
        ),
        camera
      )
      const solidHit = raycaster.intersectObject(boxes)[0]
      const hit = solidHit || raycaster.intersectObject(fadedBoxes)[0]
      if (hit?.instanceId !== undefined) {
        const indices = solidHit ? solidIndices : fadedIndices
        select.current(locations[indices[hit.instanceId]].id)
      }
    }
    const contextLost = (event: Event) => {
      event.preventDefault()
      setError('The 3D display was interrupted. Reload the page to restore it; the location list is still available.')
    }
    renderer.domElement.addEventListener('pointerdown', pointerDown)
    renderer.domElement.addEventListener('pointerup', pointerUp)
    renderer.domElement.addEventListener('webglcontextlost', contextLost)
    return () => {
      actions.current = undefined
      observer.disconnect()
      controls.dispose()
      renderer.domElement.removeEventListener('pointerdown', pointerDown)
      renderer.domElement.removeEventListener('pointerup', pointerUp)
      renderer.domElement.removeEventListener('webglcontextlost', contextLost)
      geometry.dispose()
      material.dispose()
      edgeGeometry.dispose()
      edgeMaterial.dispose()
      boxes.dispose()
      fadedBoxes.dispose()
      fadedMaterial.dispose()
      grid.geometry.dispose()
      const gridMaterials = Array.isArray(grid.material) ? grid.material : [grid.material]
      gridMaterials.forEach(item => item.dispose())
      outline.geometry.dispose()
      ;(outline.material as THREE.Material).dispose()
      renderer.dispose()
      renderer.domElement.remove()
    }
  }, [locations])

  useEffect(() => {
    actions.current?.select(selectedId)
  }, [selectedId, locations])

  useEffect(() => {
    if (focusId) actions.current?.focus(focusId)
  }, [focusId, locations])

  useEffect(() => {
    actions.current?.highlight(highlightedIds ?? null)
  }, [highlightedIds, locations])

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
      <div ref={host} className="h-[420px] w-full sm:h-[560px]" />
      {error && (
        <div
          role="alert"
          className="absolute inset-0 flex items-center justify-center p-8 text-center text-sm text-slate-600"
        >
          {error}
        </div>
      )}
      {!error && (
        <div className="absolute left-3 top-3 flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white/95 p-1 shadow-sm">
          {[
            ['Reset view', () => actions.current?.reset()],
            ['Top view', () => actions.current?.reset(true)],
            ['Zoom in', () => actions.current?.zoom(0.8)],
            ['Zoom out', () => actions.current?.zoom(1.25)],
          ].map(([label, action]) => (
            <button
              key={String(label)}
              type="button"
              className="rounded px-3 py-2 text-xs text-slate-700 hover:bg-slate-100"
              onClick={action as () => void}
            >
              {String(label)}
            </button>
          ))}
        </div>
      )}
      <div className="absolute bottom-3 left-3 rounded bg-white/90 px-3 py-2 text-xs text-slate-500">
        Drag to rotate · Scroll to zoom · Right-drag to pan
        <br />
        X: length · Y: width · Z: height
      </div>
    </div>
  )
}
