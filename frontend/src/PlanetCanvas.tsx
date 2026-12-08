import { useEffect, useRef } from 'react';

const vertexShader = `
  attribute vec2 a_position;
  varying vec2 v_uv;

  void main() {
    v_uv = a_position * 0.5 + 0.5;
    gl_Position = vec4(a_position, 0.0, 1.0);
  }
`;

const fragmentShader = `
  precision highp float;
  varying vec2 v_uv;
  uniform sampler2D u_texture;
  uniform vec2 u_resolution;
  uniform float u_rotation;
  uniform float u_time;
  const float PI = 3.14159265359;

  float hash(vec2 point) {
    return fract(sin(dot(point, vec2(127.1, 311.7))) * 43758.5453);
  }

  float landMask(vec2 uv) {
    uv.x = fract(uv.x);
    uv.y = clamp(uv.y, 0.002, 0.998);
    vec3 mapColor = texture2D(u_texture, uv).rgb;
    float oceanSignal = mapColor.b - mapColor.g * 0.72 - mapColor.r * 0.12;
    return 1.0 - smoothstep(0.04, 0.17, oceanSignal);
  }

  void main() {
    vec2 position = v_uv * 2.0 - 1.0;
    position.x *= u_resolution.x / u_resolution.y;
    float radiusSquared = dot(position, position);
    if (radiusSquared > 1.0) {
      gl_FragColor = vec4(0.0);
      return;
    }

    vec3 normal = normalize(vec3(position, sqrt(1.0 - radiusSquared)));
    float tilt = 0.16;
    vec3 tilted = vec3(normal.x,
      normal.y * cos(tilt) - normal.z * sin(tilt),
      normal.y * sin(tilt) + normal.z * cos(tilt));
    vec3 rotated = vec3(tilted.x * cos(u_rotation) - tilted.z * sin(u_rotation), tilted.y,
      tilted.x * sin(u_rotation) + tilted.z * cos(u_rotation));

    float longitude = atan(rotated.z, rotated.x) - PI * 0.5 - 0.55;
    float latitude = asin(clamp(rotated.y, -1.0, 1.0));
    vec2 mapUv = vec2(longitude / (2.0 * PI) + 0.5, latitude / PI + 0.5);
    vec3 source = texture2D(u_texture, mapUv).rgb;
    float land = landMask(mapUv);

    vec2 texel = vec2(3.0 / 2048.0, 3.0 / 1024.0);
    float coastEdge = 0.0;
    coastEdge = max(coastEdge, abs(land - landMask(mapUv + vec2(texel.x, 0.0))));
    coastEdge = max(coastEdge, abs(land - landMask(mapUv - vec2(texel.x, 0.0))));
    coastEdge = max(coastEdge, abs(land - landMask(mapUv + vec2(0.0, texel.y))));
    coastEdge = max(coastEdge, abs(land - landMask(mapUv - vec2(0.0, texel.y))));
    float coastline = smoothstep(0.18, 0.62, coastEdge);

    float latitudeDistance = abs(fract(mapUv.y * 18.0) - 0.5);
    float longitudeDistance = abs(fract(mapUv.x * 32.0) - 0.5);
    float globeGrid = 1.0 - smoothstep(0.012, 0.045, min(latitudeDistance, longitudeDistance));

    vec2 dataCell = mapUv * vec2(210.0, 105.0);
    vec2 dataPoint = fract(dataCell) - 0.5;
    float pointShape = 1.0 - smoothstep(0.12, 0.31, length(dataPoint));
    float pointNoise = step(0.48, hash(floor(dataCell)));
    float terrainSignal = smoothstep(0.12, 0.62, dot(source, vec3(0.299, 0.587, 0.114)));
    float terrainPoints = pointShape * pointNoise * land * (0.70 + terrainSignal * 0.30);
    float circuitCell = mapUv.x * 150.0;
    float circuitLine = 1.0 - smoothstep(0.012, 0.035, abs(fract(circuitCell) - 0.5));
    float landMesh = circuitLine * land * 0.18;

    vec3 color = vec3(0.001, 0.006, 0.002);
    color += vec3(0.0, 0.30, 0.015) * globeGrid;
    color += vec3(0.0, 0.20, 0.008) * landMesh;
    color += vec3(0.0, 0.90, 0.045) * coastline * 1.02;
    color += vec3(0.0, 0.68, 0.025) * terrainPoints * 0.92;

    float scanY = 0.12 + 0.76 * fract(u_time * 0.035);
    float scanDistance = abs(v_uv.y - scanY);
    color += vec3(0.0, 0.22, 0.01) * exp(-scanDistance * 90.0) * land;

    float rim = pow(1.0 - normal.z, 3.2);
    color += vec3(0.0, 0.90, 0.04) * rim * 0.48;
    color += vec3(0.0, 0.72, 0.025) * pow(rim, 2.0) * 0.18;
    color *= 1.14;
    gl_FragColor = vec4(color, 1.0);
  }
`;

function compileShader(gl: WebGLRenderingContext, type: number, source: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

export function PlanetCanvas() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const gl = canvas?.getContext('webgl', { alpha: true, antialias: true });
    if (!canvas || !gl) {
      canvas?.classList.add('planet-canvas-fallback');
      return;
    }
    const targetCanvas = canvas;
    const context = gl;

    const vertex = compileShader(gl, gl.VERTEX_SHADER, vertexShader);
    const fragment = compileShader(gl, gl.FRAGMENT_SHADER, fragmentShader);
    if (!vertex || !fragment) return;

    const program = gl.createProgram();
    if (!program) return;
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;

    const vertices = gl.createBuffer();
    if (!vertices) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, vertices);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1, -1, 1, -1, -1, 1,
      -1, 1, 1, -1, 1, 1,
    ]), gl.STATIC_DRAW);

    const position = gl.getAttribLocation(program, 'a_position');
    const resolution = gl.getUniformLocation(program, 'u_resolution');
    const rotation = gl.getUniformLocation(program, 'u_rotation');
    const time = gl.getUniformLocation(program, 'u_time');
    const textureUniform = gl.getUniformLocation(program, 'u_texture');
    const texture = gl.createTexture();
    if (!texture) return;

    const image = new Image();
    let animationFrame = 0;
    let disposed = false;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

    function resize() {
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(targetCanvas.clientWidth * pixelRatio));
      const height = Math.max(1, Math.round(targetCanvas.clientHeight * pixelRatio));
      if (targetCanvas.width !== width || targetCanvas.height !== height) {
        targetCanvas.width = width;
        targetCanvas.height = height;
      }
      context.viewport(0, 0, width, height);
    }

    function render(timestamp: number) {
      if (disposed) return;
      resize();
      context.clearColor(0, 0, 0, 0);
      context.clear(context.COLOR_BUFFER_BIT);
      context.useProgram(program);
      context.bindBuffer(context.ARRAY_BUFFER, vertices);
      context.enableVertexAttribArray(position);
      context.vertexAttribPointer(position, 2, context.FLOAT, false, 0, 0);
      context.uniform2f(resolution, targetCanvas.width, targetCanvas.height);
      context.uniform1f(rotation, reducedMotion.matches ? 0.25 : timestamp * 0.00012);
      context.uniform1f(time, reducedMotion.matches ? 0.0 : timestamp * 0.001);
      context.activeTexture(context.TEXTURE0);
      context.bindTexture(context.TEXTURE_2D, texture);
      context.uniform1i(textureUniform, 0);
      context.drawArrays(context.TRIANGLES, 0, 6);
      animationFrame = window.requestAnimationFrame(render);
    }

    image.onload = () => {
      if (disposed) return;
      context.bindTexture(context.TEXTURE_2D, texture);
      context.pixelStorei(context.UNPACK_FLIP_Y_WEBGL, 1);
      context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_S, context.REPEAT);
      context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_T, context.CLAMP_TO_EDGE);
      context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MIN_FILTER, context.LINEAR_MIPMAP_LINEAR);
      context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MAG_FILTER, context.LINEAR);
      context.texImage2D(context.TEXTURE_2D, 0, context.RGB, context.RGB, context.UNSIGNED_BYTE, image);
      context.generateMipmap(context.TEXTURE_2D);
      animationFrame = window.requestAnimationFrame(render);
    };
    // NASA SVS Blue Marble, without clouds: https://svs.gsfc.nasa.gov/3615/
    image.src = '/assets/earth-no-clouds.jpg';

    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(targetCanvas);

    return () => {
      disposed = true;
      window.cancelAnimationFrame(animationFrame);
      resizeObserver.disconnect();
      image.onload = null;
      gl.deleteTexture(texture);
      gl.deleteBuffer(vertices);
      gl.deleteProgram(program);
      gl.deleteShader(vertex);
      gl.deleteShader(fragment);
    };
  }, []);

  return <canvas ref={canvasRef} className="planet-canvas" role="img" aria-label="Planeta verde realista girando, com detalhes digitais nos continentes" />;
}
