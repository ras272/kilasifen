'use client';

import { useEffect, useRef, useState } from 'react';

const RAMP = ' .,:;-=+*#%@';
const FRAME_MS = 1000 / 24;

/**
 * Fondo ASCII de la portada: ondas que salen de un punto, como una
 * transmision. Se dibuja en un canvas con el color y la fuente que le da el
 * CSS; se detiene fuera de pantalla, con la pestana oculta, con el boton de
 * pausa y con prefers-reduced-motion (ahi queda un cuadro fijo).
 */
export function AsciiField({ className }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const syncRef = useRef<() => void>(() => {});
  const pausedRef = useRef(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;

    const still = window.matchMedia('(prefers-reduced-motion: reduce)');
    let width = 0;
    let height = 0;
    let cellW = 0;
    let cellH = 0;
    let cols = 0;
    let rows = 0;
    let elapsed = 2;
    let last = 0;
    let frame = 0;
    let onScreen = true;

    const draw = () => {
      const wide = width >= 640;
      const sx = width * (wide ? 0.64 : 0.5);
      const sy = height * (wide ? 0.32 : 0.2);
      const reach = Math.max(width, height) * (wide ? 0.45 : 0.4);
      ctx.clearRect(0, 0, width, height);
      for (let r = 0; r < rows; r++) {
        const y = r * cellH + cellH / 2;
        let line = '';
        for (let c = 0; c < cols; c++) {
          const x = c * cellW + cellW / 2;
          const d = Math.hypot(x - sx, y - sy);
          const wave = Math.sin(d * 0.05 - elapsed * 1.4);
          const grain = Math.sin(c * 0.23 + elapsed * 0.45) * Math.sin(r * 0.37 - elapsed * 0.35);
          const v = (((wave + grain * 0.45) / 1.45) * 0.5 + 0.5) * Math.exp(-d / reach);
          line += RAMP[Math.min(RAMP.length - 1, Math.floor(v * RAMP.length))];
        }
        ctx.fillText(line, 0, r * cellH);
      }
    };

    const resize = () => {
      const box = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = box.width;
      height = box.height;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const style = getComputedStyle(canvas);
      const size = parseFloat(style.fontSize);
      ctx.font = `${size}px ${style.fontFamily}`;
      ctx.textBaseline = 'top';
      ctx.fillStyle = style.color;
      cellW = ctx.measureText('M').width;
      cellH = size * 1.3;
      cols = Math.ceil(width / cellW);
      rows = Math.ceil(height / cellH);
      draw();
    };

    const tick = (now: number) => {
      frame = requestAnimationFrame(tick);
      const delta = now - last;
      if (delta < FRAME_MS) return;
      elapsed += Math.min(delta, 100) / 1000;
      last = now;
      draw();
    };

    const sync = () => {
      const run = onScreen && !document.hidden && !still.matches && !pausedRef.current;
      if (run && !frame) {
        last = performance.now();
        frame = requestAnimationFrame(tick);
      } else if (!run && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    };
    syncRef.current = sync;

    const observer = new IntersectionObserver(([entry]) => {
      onScreen = entry.isIntersecting;
      sync();
    });
    const sizer = new ResizeObserver(resize);
    observer.observe(canvas);
    sizer.observe(canvas);
    document.addEventListener('visibilitychange', sync);
    still.addEventListener('change', sync);
    resize();
    sync();

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      sizer.disconnect();
      document.removeEventListener('visibilitychange', sync);
      still.removeEventListener('change', sync);
    };
  }, []);

  return (
    <>
      <canvas ref={canvasRef} className={className} aria-hidden="true" />
      <button
        type="button"
        className="ascii-toggle"
        aria-pressed={paused}
        onClick={() => {
          pausedRef.current = !paused;
          setPaused(!paused);
          syncRef.current();
        }}
      >
        {paused ? 'Reanudar animación' : 'Pausar animación'}
      </button>
    </>
  );
}
