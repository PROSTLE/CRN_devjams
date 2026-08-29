(() => {
  const video = document.getElementById('bgVideo');
  const canvas = document.getElementById('videoCanvas');

  let targetProgress = 0;
  let currentProgress = 0;
  let duration = 0;
  let isVideoReady = false;

  // Frame Cache
  const frames = [];
  let isCachingFrames = false;
  let totalFramesToExtract = 120;
  const LERP_FACTOR = 0.12;

  // WebGL Shaders for Real-Time Edge Sharpening & Clarity Enhancement
  const vsSource = `
    attribute vec2 a_position;
    attribute vec2 a_texCoord;
    varying vec2 v_texCoord;
    void main() {
      gl_Position = vec4(a_position, 0.0, 1.0);
      v_texCoord = a_texCoord;
    }
  `;

  const fsSource = `
    precision highp float;
    uniform sampler2D u_image;
    uniform vec2 u_texSize;
    uniform float u_sharpness;
    varying vec2 v_texCoord;

    // Helper to sample texture with smart inpainting over watermark & sparkle
    vec4 sampleClean(vec2 uv) {
      vec4 col = texture2D(u_image, uv);

      // 1. Four-pointed sparkle star removal in bottom-right grass area
      vec2 starMin = vec2(0.882, 0.805);
      vec2 starMax = vec2(0.932, 0.888);

      if (uv.x >= starMin.x && uv.x <= starMax.x && uv.y >= starMin.y && uv.y <= starMax.y) {
        float dX = min(uv.x - starMin.x, starMax.x - uv.x) / 0.006;
        float dY = min(uv.y - starMin.y, starMax.y - uv.y) / 0.006;
        float mask = clamp(min(dX, dY), 0.0, 1.0);
        vec4 patch = texture2D(u_image, uv + vec2(-0.028, -0.022));
        col = mix(col, patch, mask);
      }

      // 2. Corner signature watermark removal
      if (uv.x > 0.942 && uv.y > 0.950) {
        vec4 patch = texture2D(u_image, uv + vec2(-0.022, -0.025));
        col = patch;
      }

      return col;
    }

    void main() {
      vec2 onePixel = vec2(1.0, 1.0) / u_texSize;
      
      // Clean center sample
      vec4 center = sampleClean(v_texCoord);
      
      // Clean neighbor samples for high-frequency detail recovery
      vec4 top    = sampleClean(v_texCoord + vec2(0.0, -onePixel.y));
      vec4 bottom = sampleClean(v_texCoord + vec2(0.0,  onePixel.y));
      vec4 left   = sampleClean(v_texCoord + vec2(-onePixel.x, 0.0));
      vec4 right  = sampleClean(v_texCoord + vec2( onePixel.x, 0.0));

      // Diagonal samples for extra edge fidelity
      vec4 tl = sampleClean(v_texCoord + vec2(-onePixel.x, -onePixel.y));
      vec4 tr = sampleClean(v_texCoord + vec2( onePixel.x, -onePixel.y));
      vec4 bl = sampleClean(v_texCoord + vec2(-onePixel.x,  onePixel.y));
      vec4 br = sampleClean(v_texCoord + vec2( onePixel.x,  onePixel.y));

      // High-pass Laplacian unsharp mask
      vec4 edges = (top + bottom + left + right) * 0.5 + (tl + tr + bl + br) * 0.25;
      vec4 sharpened = center + (center - edges * (1.0 / 3.0)) * u_sharpness;

      // Subtle dynamic contrast and color rich-tone enhancement
      vec3 rgb = sharpened.rgb;
      rgb = clamp((rgb - 0.5) * 1.05 + 0.5, 0.0, 1.0);

      gl_FragColor = vec4(rgb, center.a);
    }
  `;

  // Initialize WebGL
  let gl = canvas.getContext('webgl', { alpha: false, antialias: true, powerPreference: 'high-performance' });
  let program, positionBuffer, texCoordBuffer, texture, uImageLoc, uTexSizeLoc, uSharpnessLoc;
  let useWebGL = !!gl;

  function createShader(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      console.error(gl.getShaderInfoLog(shader));
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  }

  function initWebGL() {
    if (!gl) return;
    const vs = createShader(gl, gl.VERTEX_SHADER, vsSource);
    const fs = createShader(gl, gl.FRAGMENT_SHADER, fsSource);
    program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);

    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      console.error(gl.getProgramInfoLog(program));
      useWebGL = false;
      return;
    }

    gl.useProgram(program);

    uImageLoc = gl.getUniformLocation(program, 'u_image');
    uTexSizeLoc = gl.getUniformLocation(program, 'u_texSize');
    uSharpnessLoc = gl.getUniformLocation(program, 'u_sharpness');

    // Full screen quad position buffer
    positionBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1, -1,
      1, -1,
      -1, 1,
      -1, 1,
      1, -1,
      1, 1,
    ]), gl.STATIC_DRAW);

    const aPositionLoc = gl.getAttribLocation(program, 'a_position');
    gl.enableVertexAttribArray(aPositionLoc);
    gl.vertexAttribPointer(aPositionLoc, 2, gl.FLOAT, false, 0, 0);

    // Texture coordinate buffer
    texCoordBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
    updateTextureCoordinates(1280, 720);

    const aTexCoordLoc = gl.getAttribLocation(program, 'a_texCoord');
    gl.enableVertexAttribArray(aTexCoordLoc);
    gl.vertexAttribPointer(aTexCoordLoc, 2, gl.FLOAT, false, 0, 0);

    // Texture
    texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  }

  // Update UV coordinates to achieve object-fit: cover inside WebGL
  function updateTextureCoordinates(srcW, srcH) {
    if (!gl || !texCoordBuffer) return;
    const cw = canvas.width;
    const ch = canvas.height;
    if (!cw || !ch || !srcW || !srcH) return;

    const screenRatio = cw / ch;
    const videoRatio = srcW / srcH;

    let minX = 0, maxX = 1, minY = 0, maxY = 1;

    if (screenRatio > videoRatio) {
      // Screen is wider than video: crop top and bottom
      const visibleHeight = videoRatio / screenRatio;
      minY = (1 - visibleHeight) / 2;
      maxY = 1 - minY;
    } else {
      // Screen is taller than video: crop sides
      const visibleWidth = screenRatio / videoRatio;
      minX = (1 - visibleWidth) / 2;
      maxX = 1 - minX;
    }

    // In WebGL, Y is inverted relative to standard DOM texture
    gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      minX, maxY,
      maxX, maxY,
      minX, minY,
      minX, minY,
      maxX, maxY,
      maxX, minY,
    ]), gl.DYNAMIC_DRAW);
  }

  // High-DPI canvas resizing
  function resizeCanvas() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = window.innerWidth;
    const height = window.innerHeight;

    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    canvas.style.width = width + 'px';
    canvas.style.height = height + 'px';

    if (useWebGL && gl) {
      gl.viewport(0, 0, canvas.width, canvas.height);
      const vw = video.videoWidth || 2560;
      const vh = video.videoHeight || 1440;
      updateTextureCoordinates(vw, vh);
    }
  }

  window.addEventListener('resize', resizeCanvas);

  // Render a source frame through WebGL with super-sampling sharpening
  function renderFrame(source, srcW, srcH) {
    if (!source || !srcW || !srcH) return;

    if (useWebGL && gl) {
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);

      gl.uniform1i(uImageLoc, 0);
      gl.uniform2f(uTexSizeLoc, srcW, srcH);
      gl.uniform1f(uSharpnessLoc, 0.28); // Pristine edge fidelity for 1440p video

      gl.drawArrays(gl.TRIANGLES, 0, 6);
    } else {
      // 2D Canvas fallback
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      const cw = canvas.width;
      const ch = canvas.height;
      const hRatio = cw / srcW;
      const vRatio = ch / srcH;
      const ratio = Math.max(hRatio, vRatio);
      const destW = srcW * ratio;
      const destH = srcH * ratio;
      const destX = (cw - destW) / 2;
      const destY = (ch - destH) / 2;
      ctx.drawImage(source, 0, 0, srcW, srcH, destX, destY, destW, destH);
    }
  }

  // Rapid background frame extraction for zero-latency 60/120fps scrub
  async function extractFrames() {
    if (isCachingFrames || !duration || duration <= 0) return;
    isCachingFrames = true;

    const offVideo = document.createElement('video');
    offVideo.src = video.src;
    offVideo.muted = true;
    offVideo.playsInline = true;
    offVideo.preload = 'auto';

    await new Promise((resolve) => {
      offVideo.onloadeddata = resolve;
      offVideo.load();
    });

    const vw = offVideo.videoWidth || 2560;
    const vh = offVideo.videoHeight || 1440;
    updateTextureCoordinates(vw, vh);

    const step = (duration - 0.04) / (totalFramesToExtract - 1);

    for (let i = 0; i < totalFramesToExtract; i++) {
      const seekTime = Math.min(duration - 0.01, i * step);
      await new Promise((resolve) => {
        const onSeeked = async () => {
          offVideo.removeEventListener('seeked', onSeeked);
          try {
            const bitmap = await createImageBitmap(offVideo, {
              resizeQuality: 'high'
            });
            frames[i] = { bitmap, width: vw, height: vh };
          } catch (err) {
            console.warn('Bitmap extraction fallback', err);
          }
          resolve();
        };
        offVideo.addEventListener('seeked', onSeeked);
        offVideo.currentTime = seekTime;
      });
    }
  }

  function initVideo() {
    video.pause();
    video.currentTime = 0;

    const onMetadata = () => {
      if (video.duration && !isNaN(video.duration) && video.duration > 0) {
        duration = video.duration;
        isVideoReady = true;
        const vw = video.videoWidth || 1280;
        const vh = video.videoHeight || 720;
        updateTextureCoordinates(vw, vh);

        const drawInitial = () => {
          renderFrame(video, vw, vh);
        };

        if (video.readyState >= 2) {
          drawInitial();
        } else {
          video.addEventListener('canplay', drawInitial, { once: true });
        }

        extractFrames();
      }
    };

    if (video.readyState >= 1) {
      onMetadata();
    } else {
      video.addEventListener('loadedmetadata', onMetadata);
    }
  }

  // Pointer position tracking
  function updateTargetPosition(clientX) {
    const width = window.innerWidth;
    if (width > 0) {
      targetProgress = Math.max(0, Math.min(1, clientX / width));
    }
  }

  window.addEventListener('mousemove', (e) => {
    updateTargetPosition(e.clientX);
  }, { passive: true });

  window.addEventListener('touchmove', (e) => {
    if (e.touches.length > 0) {
      updateTargetPosition(e.touches[0].clientX);
    }
  }, { passive: true });

  window.addEventListener('touchstart', (e) => {
    if (e.touches.length > 0) {
      updateTargetPosition(e.touches[0].clientX);
    }
  }, { passive: true });

  // Main Render Loop running at display refresh rate (60Hz / 120Hz)
  let lastDrawnIndex = -1;

  function render() {
    const delta = targetProgress - currentProgress;
    currentProgress += delta * LERP_FACTOR;

    if (isVideoReady && duration > 0) {
      if (frames.length > 10) {
        const frameIndex = Math.min(
          frames.length - 1,
          Math.max(0, Math.floor(currentProgress * (frames.length - 1)))
        );

        if (frames[frameIndex] && frameIndex !== lastDrawnIndex) {
          const f = frames[frameIndex];
          renderFrame(f.bitmap, f.width, f.height);
          lastDrawnIndex = frameIndex;
        }
      } else {
        const targetTime = currentProgress * duration;
        if (Math.abs(video.currentTime - targetTime) > 0.01) {
          video.currentTime = Math.max(0, Math.min(duration - 0.001, targetTime));
        }
        if (video.videoWidth) {
          renderFrame(video, video.videoWidth, video.videoHeight);
        }
      }
    }

    requestAnimationFrame(render);
  }

  initWebGL();
  resizeCanvas();
  initVideo();
  requestAnimationFrame(render);

  window.addEventListener('dragstart', (e) => e.preventDefault());
})();
