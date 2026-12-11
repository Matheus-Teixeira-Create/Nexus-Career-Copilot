import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const DESIGN_WIDTH = 771;
const DESIGN_HEIGHT = 708;
const GLOBE_URL = '/assets/nexus-globe.glb';

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function collectMaterials(root: THREE.Object3D) {
  const materials = new Set<THREE.Material>();
  root.traverse((object) => {
    if (object instanceof THREE.Mesh) {
      const list = Array.isArray(object.material) ? object.material : [object.material];
      list.forEach((material) => materials.add(material));
    }
  });
  return materials;
}

function disposeGlobe(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = collectMaterials(root);
  const textures = new Set<THREE.Texture>();
  root.traverse((object) => {
    if (object instanceof THREE.Mesh) geometries.add(object.geometry);
  });
  materials.forEach((material) => {
    Object.values(material).forEach((value) => {
      if (value instanceof THREE.Texture) textures.add(value);
    });
  });
  geometries.forEach((geometry) => geometry.dispose());
  materials.forEach((material) => material.dispose());
  textures.forEach((texture) => texture.dispose());
}

function fitModelToCanvas(model: THREE.Object3D) {
  const bounds = new THREE.Box3().setFromObject(model);
  if (bounds.isEmpty()) return model;
  const size = bounds.getSize(new THREE.Vector3());
  const center = bounds.getCenter(new THREE.Vector3());
  const maxDimension = Math.max(size.x, size.y, size.z);
  if (!Number.isFinite(maxDimension) || maxDimension <= 0) return model;

  model.position.sub(center);
  const fitScale = Math.min(DESIGN_WIDTH, DESIGN_HEIGHT) * 0.96 / maxDimension;
  model.scale.multiplyScalar(fitScale);
  return model;
}

function optimizeStaticScene(source: THREE.Group, canMerge: boolean) {
  if (!canMerge) return fitModelToCanvas(source);

  const batches = new Map<string, { material: THREE.Material; geometries: THREE.BufferGeometry[] }>();
  const sourceGeometries = new Set<THREE.BufferGeometry>();
  let compatible = true;
  source.updateMatrixWorld(true);

  source.traverse((object) => {
    if (!(object instanceof THREE.Mesh)) {
      if (object !== source && object.children.length === 0 && object.type !== 'Group') compatible = false;
      return;
    }
    if (object instanceof THREE.SkinnedMesh || Array.isArray(object.material)) {
      compatible = false;
      return;
    }

    const material = object.material as THREE.Material;
    const geometry = object.geometry.clone();
    geometry.applyMatrix4(object.matrixWorld);
    sourceGeometries.add(object.geometry);
    const batch = batches.get(material.uuid) ?? { material, geometries: [] };
    batch.geometries.push(geometry);
    batches.set(material.uuid, batch);
  });

  if (!compatible || batches.size === 0) {
    batches.forEach((batch) => batch.geometries.forEach((geometry) => geometry.dispose()));
    return fitModelToCanvas(source);
  }

  const combined = new THREE.Group();
  const mergedGeometries: THREE.BufferGeometry[] = [];
  for (const batch of batches.values()) {
    const geometry = mergeGeometries(batch.geometries, false);
    if (!geometry) {
      batches.forEach((candidate) => candidate.geometries.forEach((item) => item.dispose()));
      mergedGeometries.forEach((item) => item.dispose());
      return fitModelToCanvas(source);
    }
    mergedGeometries.push(geometry);
    combined.add(new THREE.Mesh(geometry, batch.material));
  }

  sourceGeometries.forEach((geometry) => geometry.dispose());
  return fitModelToCanvas(combined);
}

export function PlanetCanvas({ interactive = true, onReady, className = '' }: { interactive?: boolean; onReady?: () => void; className?: string } = {}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const targetCanvas = canvas;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas: targetCanvas,
        alpha: true,
        antialias: true,
        powerPreference: 'low-power',
      });
    } catch {
      targetCanvas.classList.add('planet-canvas-fallback');
      onReadyRef.current?.();
      return () => targetCanvas.classList.remove('planet-canvas-fallback');
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
    renderer.setClearColor(0x010b0b, 0);
    renderer.toneMapping = THREE.NoToneMapping;

    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 1600);
    camera.position.z = 800;
    const tilt = new THREE.Group();
    const globe = new THREE.Group();
    tilt.add(globe);
    scene.add(tilt);

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const pointers = new Map<number, { x: number; y: number }>();
    let disposed = false;
    let dragging = false;
    let hasInteracted = false;
    let previousPinchDistance = 0;
    let lastX = 0;
    let lastY = 0;
    let lastInputTime = 0;
    let previousFrameTime = 0;
    let yawVelocity = 0;
    let pitchVelocity = 0;
    let resizeObserver: ResizeObserver | undefined;
    let loadedModel: THREE.Object3D | undefined;
    let mixer: THREE.AnimationMixer | undefined;
    let materials = new Set<THREE.Material>();
    let textures = new Set<THREE.Texture>();

    function resize() {
      const width = Math.max(1, targetCanvas.clientWidth);
      const height = Math.max(1, targetCanvas.clientHeight);
      renderer.setSize(width, height, false);
      const aspect = width / height;
      const designAspect = DESIGN_WIDTH / DESIGN_HEIGHT;
      let halfWidth: number;
      let halfHeight: number;
      if (aspect > designAspect) {
        halfHeight = DESIGN_HEIGHT / 2;
        halfWidth = halfHeight * aspect;
      } else {
        halfWidth = DESIGN_WIDTH / 2;
        halfHeight = halfWidth / aspect;
      }
      camera.left = -halfWidth;
      camera.right = halfWidth;
      camera.top = halfHeight;
      camera.bottom = -halfHeight;
      camera.updateProjectionMatrix();
    }

    function fallback() {
      if (disposed) return;
      targetCanvas.classList.remove('planet-canvas-interactive', 'planet-canvas-dragging');
      targetCanvas.classList.add('planet-canvas-fallback');
      renderer.setAnimationLoop(null);
      onReadyRef.current?.();
    }

    function startAnimation() {
      targetCanvas.classList.remove('planet-canvas-fallback');
      targetCanvas.classList.toggle('planet-canvas-interactive', interactive);
      previousFrameTime = 0;
      renderer.setAnimationLoop((time) => {
        if (disposed) return;
        const delta = previousFrameTime ? Math.min(time - previousFrameTime, 40) : 16;
        previousFrameTime = time;
        if (reducedMotion.matches) {
          yawVelocity = 0;
          pitchVelocity = 0;
        } else if (!dragging) {
          if (!hasInteracted) {
            globe.rotation.y += delta * 0.000045;
          } else {
            if (Math.abs(yawVelocity) > 0.00002) {
              globe.rotation.y += yawVelocity * delta;
              yawVelocity *= Math.exp(-delta / 850);
            } else {
              yawVelocity = 0;
            }
            if (Math.abs(pitchVelocity) > 0.00002) {
              tilt.rotation.x = clamp(tilt.rotation.x + pitchVelocity * delta, -0.9, 0.9);
              pitchVelocity *= Math.exp(-delta / 850);
            } else {
              pitchVelocity = 0;
            }
          }
        }
        mixer?.update(delta / 1000);
        renderer.render(scene, camera);
      });
    }

    function textureSet(material: THREE.Material) {
      Object.values(material).forEach((value) => {
        if (value instanceof THREE.Texture) textures.add(value);
      });
    }

    function onModelLoaded(gltf: { scene: THREE.Group; animations: THREE.AnimationClip[] }) {
      if (disposed) {
        disposeGlobe(gltf.scene);
        return;
      }
      materials = collectMaterials(gltf.scene);
      materials.forEach(textureSet);
      const model = optimizeStaticScene(gltf.scene, gltf.animations.length === 0);
      loadedModel = model;
      globe.add(model);
      if (gltf.animations.length > 0) {
        mixer = new THREE.AnimationMixer(model);
        gltf.animations.forEach((clip) => mixer?.clipAction(clip).play());
      }
      resize();
      startAnimation();
      onReadyRef.current?.();
    }

    function pointerDown(event: PointerEvent) {
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      try {
        targetCanvas.setPointerCapture(event.pointerId);
      } catch {
        // Pointer capture may be unavailable on older browsers.
      }
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      dragging = true;
      yawVelocity = 0;
      pitchVelocity = 0;
      lastX = event.clientX;
      lastY = event.clientY;
      lastInputTime = event.timeStamp;
      previousPinchDistance = getPinchDistance();
      targetCanvas.classList.add('planet-canvas-dragging');
      event.preventDefault();
    }

    function pointerMove(event: PointerEvent) {
      if (!pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.size >= 2) {
        const distance = getPinchDistance();
        if (previousPinchDistance > 0 && distance > 0) {
          camera.zoom = clamp(camera.zoom * (distance / previousPinchDistance), 0.6, 2.5);
          camera.updateProjectionMatrix();
        }
        previousPinchDistance = distance;
        return;
      }

      const deltaX = event.clientX - lastX;
      const deltaY = event.clientY - lastY;
      const duration = Math.max(event.timeStamp - lastInputTime, 8);
      const yawChange = deltaX * 0.0065;
      const pitchChange = deltaY * 0.0045;
      globe.rotation.y += yawChange;
      tilt.rotation.x = clamp(tilt.rotation.x + pitchChange, -0.9, 0.9);
      if (deltaX !== 0 || deltaY !== 0) hasInteracted = true;
      yawVelocity = clamp(yawVelocity * 0.66 + (yawChange / duration) * 0.34, -0.0045, 0.0045);
      pitchVelocity = clamp(pitchVelocity * 0.66 + (pitchChange / duration) * 0.34, -0.003, 0.003);
      lastX = event.clientX;
      lastY = event.clientY;
      lastInputTime = event.timeStamp;
      event.preventDefault();
    }

    function getPinchDistance() {
      const positions = Array.from(pointers.values());
      if (positions.length < 2) return 0;
      return Math.hypot(positions[0].x - positions[1].x, positions[0].y - positions[1].y);
    }

    function pointerEnd(event: PointerEvent) {
      if (!pointers.has(event.pointerId)) return;
      pointers.delete(event.pointerId);
      previousPinchDistance = getPinchDistance();
      if (pointers.size === 1) {
        const remaining = Array.from(pointers.values())[0];
        lastX = remaining.x;
        lastY = remaining.y;
        lastInputTime = event.timeStamp;
      }
      if (pointers.size === 0) {
        dragging = false;
        targetCanvas.classList.remove('planet-canvas-dragging');
        previousFrameTime = 0;
      }
    }

    function wheel(event: WheelEvent) {
      event.preventDefault();
      camera.zoom = clamp(camera.zoom * Math.exp(-event.deltaY * 0.0012), 0.6, 2.5);
      camera.updateProjectionMatrix();
    }

    function keyDown(event: KeyboardEvent) {
      const step = 0.07;
      if (event.key === 'ArrowLeft') globe.rotation.y -= step;
      else if (event.key === 'ArrowRight') globe.rotation.y += step;
      else if (event.key === 'ArrowUp') tilt.rotation.x = clamp(tilt.rotation.x + step, -0.9, 0.9);
      else if (event.key === 'ArrowDown') tilt.rotation.x = clamp(tilt.rotation.x - step, -0.9, 0.9);
      else return;
      hasInteracted = true;
      yawVelocity = 0;
      pitchVelocity = 0;
      event.preventDefault();
    }

    function contextLost(event: Event) {
      event.preventDefault();
      fallback();
    }

    if (interactive) {
      targetCanvas.addEventListener('pointerdown', pointerDown);
      targetCanvas.addEventListener('pointermove', pointerMove);
      targetCanvas.addEventListener('pointerup', pointerEnd);
      targetCanvas.addEventListener('pointercancel', pointerEnd);
      targetCanvas.addEventListener('lostpointercapture', pointerEnd);
      targetCanvas.addEventListener('wheel', wheel, { passive: false });
      targetCanvas.addEventListener('keydown', keyDown);
    }
    targetCanvas.addEventListener('webglcontextlost', contextLost);
    window.addEventListener('resize', resize);
    resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(targetCanvas);
    resize();

    new GLTFLoader().load(GLOBE_URL, onModelLoaded, undefined, fallback);

    return () => {
      disposed = true;
      renderer.setAnimationLoop(null);
      resizeObserver?.disconnect();
      window.removeEventListener('resize', resize);
      if (interactive) {
        targetCanvas.removeEventListener('pointerdown', pointerDown);
        targetCanvas.removeEventListener('pointermove', pointerMove);
        targetCanvas.removeEventListener('pointerup', pointerEnd);
        targetCanvas.removeEventListener('pointercancel', pointerEnd);
        targetCanvas.removeEventListener('lostpointercapture', pointerEnd);
        targetCanvas.removeEventListener('wheel', wheel);
        targetCanvas.removeEventListener('keydown', keyDown);
      }
      targetCanvas.removeEventListener('webglcontextlost', contextLost);
      if (loadedModel) disposeGlobe(loadedModel);
      else {
        materials.forEach((material) => material.dispose());
        textures.forEach((texture) => texture.dispose());
      }
      renderer.dispose();
      targetCanvas.classList.remove('planet-canvas-interactive', 'planet-canvas-dragging', 'planet-canvas-fallback');
    };
  }, [interactive]);

  return (
    <canvas
      ref={canvasRef}
      className={`planet-canvas ${className}`.trim()}
      role="img"
      aria-label={interactive ? 'Globo Nexus 3D interativo. Arraste para girar, use dois dedos para aproximar ou as setas do teclado para explorar.' : 'Globo Nexus 3D em rotação automática.'}
      aria-keyshortcuts={interactive ? 'ArrowLeft ArrowRight ArrowUp ArrowDown' : undefined}
      tabIndex={interactive ? 0 : -1}
    />
  );
}
