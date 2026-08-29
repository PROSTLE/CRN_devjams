import { useEffect, useRef } from "react";

/**
 * components/landing/HelloHero.tsx — Interactive WebGL Hero Section (hello.mp4)
 *
 * Dedicated landing experience for the Check-in page (/checkin).
 *
 * Features:
 * - WebGL custom fragment shader with Laplacian unsharp mask & cover aspect ratio
 * - High-speed in-memory ImageBitmap frame cache for zero-stutter 60/120fps cursor scrubbing
 * - Horizontal mouse / touch tracking with lerp interpolation
 * - "Share a thought →" and "Start Session ↗" trigger onStart() to reveal the walkthrough
 */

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

  vec4 sampleClean(vec2 uv) {
    vec4 col = texture2D(u_image, uv);

    // Smart inpainting
    vec2 starMin = vec2(0.882, 0.805);
    vec2 starMax = vec2(0.932, 0.888);
    if (uv.x >= starMin.x && uv.x <= starMax.x && uv.y >= starMin.y && uv.y <= starMax.y) {
      float dX = min(uv.x - starMin.x, starMax.x - uv.x) / 0.006;
      float dY = min(uv.y - starMin.y, starMax.y - uv.y) / 0.006;
      float mask = clamp(min(dX, dY), 0.0, 1.0);
      vec4 patch = texture2D(u_image, uv + vec2(-0.028, -0.022));
      col = mix(col, patch, mask);
    }
    if (uv.x > 0.942 && uv.y > 0.950) {
      vec4 patch = texture2D(u_image, uv + vec2(-0.022, -0.025));
      col = patch;
    }
    return col;
  }

  void main() {
    vec2 onePixel = vec2(1.0, 1.0) / u_texSize;
    vec4 center = sampleClean(v_texCoord);
    vec4 top    = sampleClean(v_texCoord + vec2(0.0, -onePixel.y));
    vec4 bottom = sampleClean(v_texCoord + vec2(0.0,  onePixel.y));
    vec4 left   = sampleClean(v_texCoord + vec2(-onePixel.x, 0.0));
    vec4 right  = sampleClean(v_texCoord + vec2( onePixel.x, 0.0));

    vec4 tl = sampleClean(v_texCoord + vec2(-onePixel.x, -onePixel.y));
    vec4 tr = sampleClean(v_texCoord + vec2( onePixel.x, -onePixel.y));
    vec4 bl = sampleClean(v_texCoord + vec2(-onePixel.x,  onePixel.y));
    vec4 br = sampleClean(v_texCoord + vec2( onePixel.x,  onePixel.y));

    vec4 edges = (top + bottom + left + right) * 0.5 + (tl + tr + bl + br) * 0.25;
    vec4 sharpened = center + (center - edges * (1.0 / 3.0)) * u_sharpness;

    vec3 rgb = sharpened.rgb;
    rgb = clamp((rgb - 0.5) * 1.05 + 0.5, 0.0, 1.0);

    gl_FragColor = vec4(rgb, center.a);
  }
`;

interface HelloHeroProps {
  onStart?: () => void;
}

export default function HelloHero({ onStart }: HelloHeroProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const video = videoRef.current;
    if (!canvas || !video) return;

    let targetProgress = 0;
    let currentProgress = 0;
    const frames: ImageBitmap[] = [];
    let isDestroyed = false;

    // Initialize WebGL
    let gl = canvas.getContext("webgl", {
      alpha: false,
      antialias: true,
      powerPreference: "high-performance",
    });

    let useWebGL = !!gl;
    let program: WebGLProgram | null = null;
    let texCoordBuffer: WebGLBuffer | null = null;
    let texture: WebGLTexture | null = null;
    let uImageLoc: WebGLUniformLocation | null = null;
    let uTexSizeLoc: WebGLUniformLocation | null = null;
    let uSharpnessLoc: WebGLUniformLocation | null = null;

    function createShader(glCtx: WebGLRenderingContext, type: number, source: string) {
      const shader = glCtx.createShader(type);
      if (!shader) return null;
      glCtx.shaderSource(shader, source);
      glCtx.compileShader(shader);
      if (!glCtx.getShaderParameter(shader, glCtx.COMPILE_STATUS)) {
        console.error(glCtx.getShaderInfoLog(shader));
        glCtx.deleteShader(shader);
        return null;
      }
      return shader;
    }

    if (gl) {
      const vs = createShader(gl, gl.VERTEX_SHADER, vsSource);
      const fs = createShader(gl, gl.FRAGMENT_SHADER, fsSource);
      if (vs && fs) {
        program = gl.createProgram();
        if (program) {
          gl.attachShader(program, vs);
          gl.attachShader(program, fs);
          gl.linkProgram(program);

          if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
            console.error(gl.getProgramInfoLog(program));
            useWebGL = false;
          } else {
            gl.useProgram(program);
            uImageLoc = gl.getUniformLocation(program, "u_image");
            uTexSizeLoc = gl.getUniformLocation(program, "u_texSize");
            uSharpnessLoc = gl.getUniformLocation(program, "u_sharpness");

            const positionBuffer = gl.createBuffer();
            gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
            gl.bufferData(
              gl.ARRAY_BUFFER,
              new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
              gl.STATIC_DRAW
            );

            const aPositionLoc = gl.getAttribLocation(program, "a_position");
            gl.enableVertexAttribArray(aPositionLoc);
            gl.vertexAttribPointer(aPositionLoc, 2, gl.FLOAT, false, 0, 0);

            texCoordBuffer = gl.createBuffer();
            gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);

            const aTexCoordLoc = gl.getAttribLocation(program, "a_texCoord");
            gl.enableVertexAttribArray(aTexCoordLoc);
            gl.vertexAttribPointer(aTexCoordLoc, 2, gl.FLOAT, false, 0, 0);

            texture = gl.createTexture();
            gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          }
        }
      }
    }

    function updateTextureCoordinates(srcW: number, srcH: number) {
      if (!gl || !texCoordBuffer || !canvas) return;
      const cw = canvas.width;
      const ch = canvas.height;
      if (!cw || !ch || !srcW || !srcH) return;

      const screenRatio = cw / ch;
      const videoRatio = srcW / srcH;

      let minX = 0,
        maxX = 1,
        minY = 0,
        maxY = 1;

      if (screenRatio > videoRatio) {
        const visibleHeight = videoRatio / screenRatio;
        minY = (1 - visibleHeight) / 2;
        maxY = 1 - minY;
      } else {
        const visibleWidth = screenRatio / videoRatio;
        minX = (1 - visibleWidth) / 2;
        maxX = 1 - minX;
      }

      gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
      gl.bufferData(
        gl.ARRAY_BUFFER,
        new Float32Array([
          minX,
          maxY,
          maxX,
          maxY,
          minX,
          minY,
          minX,
          minY,
          maxX,
          maxY,
          maxX,
          minY,
        ]),
        gl.DYNAMIC_DRAW
      );
    }

    function resizeCanvas() {
      if (!canvas || isDestroyed) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const width = canvas.parentElement?.clientWidth || window.innerWidth;
      const height = canvas.parentElement?.clientHeight || window.innerHeight;

      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);

      if (useWebGL && gl) {
        gl.viewport(0, 0, canvas.width, canvas.height);
        const vw = video?.videoWidth || 2560;
        const vh = video?.videoHeight || 1440;
        updateTextureCoordinates(vw, vh);
      }
    }

    resizeCanvas();
    window.addEventListener("resize", resizeCanvas);

    function renderFrame(source: ImageBitmap | HTMLVideoElement | HTMLCanvasElement, srcW: number, srcH: number) {
      if (!source || !srcW || !srcH || !canvas) return;

      if (useWebGL && gl && texture && uImageLoc && uTexSizeLoc && uSharpnessLoc) {
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);

        gl.uniform1i(uImageLoc, 0);
        gl.uniform2f(uTexSizeLoc, srcW, srcH);
        gl.uniform1f(uSharpnessLoc, 0.28);

        gl.drawArrays(gl.TRIANGLES, 0, 6);
      } else {
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        const cw = canvas.width;
        const ch = canvas.height;
        const ratio = Math.max(cw / srcW, ch / srcH);
        const destW = srcW * ratio;
        const destH = srcH * ratio;
        const destX = (cw - destW) / 2;
        const destY = (ch - destH) / 2;
        ctx.drawImage(source, 0, 0, srcW, srcH, destX, destY, destW, destH);
      }
    }

    // Frame pre-extraction
    async function extractFrames() {
      if (!video) return;
      const offVideo = document.createElement("video");
      offVideo.src = video.src;
      offVideo.muted = true;
      offVideo.playsInline = true;
      offVideo.preload = "auto";

      await new Promise((resolve) => {
        offVideo.onloadedmetadata = resolve;
        offVideo.load();
      });

      const totalFrames = 100;
      const dur = offVideo.duration || 4.0;
      const step = dur / totalFrames;

      for (let i = 0; i < totalFrames; i++) {
        if (isDestroyed) break;
        offVideo.currentTime = i * step;
        await new Promise((resolve) => {
          offVideo.onseeked = resolve;
        });
        if (typeof createImageBitmap === "function") {
          try {
            const bmp = await createImageBitmap(offVideo);
            frames.push(bmp);
          } catch {
            break;
          }
        }
      }
    }

    // Animation Loop
    let rafId: number;
    function loop() {
      if (isDestroyed) return;
      currentProgress += (targetProgress - currentProgress) * 0.12;

      if (frames.length > 0) {
        const idx = Math.min(
          frames.length - 1,
          Math.max(0, Math.floor(currentProgress * (frames.length - 1)))
        );
        const bmp = frames[idx];
        if (bmp) {
          renderFrame(bmp, bmp.width, bmp.height);
        }
      } else if (video && !isNaN(video.duration) && video.duration > 0) {
        const targetTime = currentProgress * (video.duration - 0.05);
        if (Math.abs(video.currentTime - targetTime) > 0.01 && !video.seeking) {
          video.currentTime = targetTime;
        }
        if (video.videoWidth > 0) {
          renderFrame(video, video.videoWidth, video.videoHeight);
        }
      }

      rafId = requestAnimationFrame(loop);
    }

    const onMouseMove = (e: MouseEvent) => {
      const rect = containerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
      targetProgress = x / rect.width;
    };

    const onTouchMove = (e: TouchEvent) => {
      const touch = e.touches[0];
      const rect = containerRef.current?.getBoundingClientRect();
      if (!rect || !touch) return;
      const x = Math.max(0, Math.min(rect.width, touch.clientX - rect.left));
      targetProgress = x / rect.width;
    };

    const container = containerRef.current;
    if (container) {
      container.addEventListener("mousemove", onMouseMove);
      container.addEventListener("touchmove", onTouchMove, { passive: true });
    }

    video.onloadedmetadata = () => {
      video.currentTime = 0.001;
      resizeCanvas();
      extractFrames().catch(console.warn);
    };

    rafId = requestAnimationFrame(loop);

    return () => {
      isDestroyed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resizeCanvas);
      if (container) {
        container.removeEventListener("mousemove", onMouseMove);
        container.removeEventListener("touchmove", onTouchMove);
      }
      frames.forEach((f) => f.close && f.close());
    };
  }, []);

  return (
    <div
      ref={containerRef}
      className="relative w-full h-screen h-[100dvh] overflow-hidden bg-[#0E1111] text-[#CFD0CD] select-none"
    >
      {/* Real-time WebGL Video Canvas */}
      <canvas
        ref={canvasRef}
        className="absolute inset-0 w-full h-full block z-0 pointer-events-none transform-gpu"
      />

      {/* Hidden Source Video */}
      <video
        ref={videoRef}
        src="/hello.mp4"
        muted
        playsInline
        preload="auto"
        className="absolute inset-0 w-full h-full object-cover opacity-0 pointer-events-none"
      />

      {/* Subtle Ambient Vignettes */}
      <div className="absolute inset-0 bg-gradient-to-t from-[#0E1111]/80 via-transparent to-[#0E1111]/40 pointer-events-none z-10" />

      {/* Top-Left Hero Header */}
      <div className="absolute top-28 sm:top-36 left-8 sm:left-14 lg:left-20 z-20 pointer-events-auto">
        <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#2D2621]/40 border border-[#CFD0CD]/15 backdrop-blur-md text-[11px] font-sans-ui uppercase tracking-[0.2em] text-[#8A9992] mb-3 shadow-sm">
          <span>✦ A warm space for your mind</span>
        </div>
        <h1 className="text-5xl sm:text-7xl lg:text-[88px] font-editorial italic font-normal leading-[1.02] tracking-tight text-[#CFD0CD] drop-shadow-[0_2px_12px_rgba(0,0,0,0.6)]">
          Hi Rishith
        </h1>
        <p className="text-xl sm:text-2xl font-sans-ui text-[#CFD0CD]/90 font-medium mt-3 drop-shadow-[0_1px_6px_rgba(0,0,0,0.5)]">
          How are you??
        </p>
      </div>

      {/* Floating Mood/Reminder Card (Bottom-Right) -> Transfers to Check-in Walkthrough */}
      <div className="absolute bottom-16 sm:bottom-20 right-6 sm:right-12 lg:right-16 z-20 max-w-[340px] p-5 rounded-2xl bg-[#2D2621]/35 border border-[#CFD0CD]/15 backdrop-blur-md shadow-2xl pointer-events-auto transition-transform hover:scale-[1.02]">
        <div className="text-[10px] font-sans-ui font-semibold uppercase tracking-[0.22em] text-[#8A9992] mb-2 flex items-center gap-1">
          <span>✦ A GENTLE REMINDER</span>
        </div>
        <p className="text-xs sm:text-[13px] font-sans-ui text-[#CFD0CD] leading-relaxed font-normal opacity-95">
          Take a deep, slow breath. You are carrying so much with quiet grace — pause, relax your
          shoulders, and know that you are deeply valued today.
        </p>
        <button
          type="button"
          onClick={onStart}
          className="inline-flex items-center gap-1.5 text-xs font-sans-ui font-semibold text-white mt-4 group hover:text-emerald-300 transition-colors cursor-pointer bg-transparent border-0 p-0"
        >
          <span>Share a thought</span>
          <span className="group-hover:translate-x-1 transition-transform">→</span>
        </button>
      </div>

      {/* Minimalistic Bottom Feature Ticker (Bottom-Left) */}
      <div className="absolute bottom-6 sm:bottom-8 left-8 sm:left-14 lg:left-20 z-20 flex flex-wrap items-center gap-2 sm:gap-3 text-[10px] sm:text-[11px] font-sans-ui uppercase tracking-[0.16em] text-[#8A9992]/90 pointer-events-none">
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400/80" /> REAL-TIME PRESENCE
        </span>
        <span className="opacity-40">·</span>
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-cyan-400/80" /> SAFE & PRIVATE
        </span>
        <span className="opacity-40">·</span>
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-purple-400/80" /> ZERO JUDGMENT
        </span>
        <span className="opacity-40">·</span>
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-amber-400/80" /> UNHURRIED THOUGHTS
        </span>
      </div>
    </div>
  );
}
