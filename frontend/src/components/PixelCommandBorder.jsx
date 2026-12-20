import { useLayoutEffect, useRef } from 'react';

const BLEED = 16;
const GRID = 4;
const INK = {
  news: { highlight: '#FFF1E6', head: '#FF922B', core: '#F76707', mid: '#D9480F', dark: '#9A3412', ink: '#111111' },
  research: { highlight: '#E6F7F5', head: '#5EEAD4', core: '#14B8A6', mid: '#0F766E', dark: '#115E59', ink: '#0F172A' },
};

const wrap = (value, length) => ((value % length) + length) % length;
const snap = value => Math.round(value / GRID) * GRID;

function perimeter(width, height) {
  const right = Math.floor((width + 12) / GRID);
  const down = Math.floor((height + 12) / GRID);
  const size = 2 * (right + down);
  const near = BLEED - 6;
  const farX = near + right * GRID;
  const farY = near + down * GRID;
  function point(index) {
    const cell = wrap(Math.floor(index), size);
    if (cell < right) return [near + cell * GRID, near, 0, -1];
    if (cell < right + down) return [farX, near + (cell - right) * GRID, 1, 0];
    if (cell < 2 * right + down) return [farX - (cell - right - down) * GRID, farY, 0, 1];
    return [near, farY - (cell - 2 * right - down) * GRID, -1, 0];
  }
  return { size, right, down, point };
}

function rectangle(ctx, color, x, y, width, height) {
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x), Math.round(y), width, height);
}

function brackets(ctx, width, height, colors, outward, flash) {
  for (const horizontal of [-1, 1]) {
    for (const vertical of [-1, 1]) {
      const x = horizontal < 0 ? BLEED - 8 - outward : BLEED + width + 4 + outward;
      const y = vertical < 0 ? BLEED - 8 - outward : BLEED + height + 4 + outward;
      const xTip = x - horizontal * 16;
      const yTip = y - vertical * 16;
      rectangle(ctx, colors.mid, Math.min(x, xTip), y, 20, 4);
      rectangle(ctx, colors.mid, x, Math.min(y, yTip), 4, 20);
      rectangle(ctx, colors.core, x, y, 4, 4);
      rectangle(ctx, flash ? colors.highlight : colors.ink, xTip, y, 4, 4);
      rectangle(ctx, flash ? colors.highlight : colors.ink, x, yTip, 4, 4);
    }
  }
}

function packet(ctx, rail, index, direction, heavy, colors, emphatic) {
  const length = Math.max(6, Math.floor(rail.size * (heavy ? .25 : .16)));
  for (let offset = length - 1; offset >= 0; offset -= 1) {
    const fraction = offset / length;
    if (offset > 2 && (fraction > .62 ? offset % 5 === 1 || offset % 5 === 2 : offset % 9 === 6)) continue;
    const [x, y, nx, ny] = rail.point(index - direction * offset);
    const thick = offset < 2 ? 8 : fraction < .23 ? (heavy ? 8 : 6) : fraction < .52 ? 6 : 4;
    const color = offset === 0 ? (emphatic ? colors.highlight : colors.head) : offset < 2 ? colors.head
      : fraction < .27 ? colors.core : fraction < .61 ? colors.mid : offset % 4 ? colors.dark : colors.ink;
    rectangle(ctx, color, x - (nx < 0 ? thick - GRID : 0), y - (ny < 0 ? thick - GRID : 0),
      nx ? thick : GRID, ny ? thick : GRID);
    if (!offset) {
      rectangle(ctx, emphatic ? colors.highlight : colors.head,
        x - (nx < 0 ? 4 : 0) - (ny ? 2 : 0), y - (ny < 0 ? 4 : 0) - (nx ? 2 : 0), 8, 8);
    }
    if (heavy && offset > 1 && fraction < .56 && offset % 4 < 2) {
      rectangle(ctx, colors.dark, x + nx * 6, y + ny * 6, 4, 4);
    }
  }
}

function spark(rail, index, direction) {
  const [x, y, nx, ny] = rail.point(index + direction * (3 + Math.floor(Math.random() * 5)));
  const distance = Math.random() < .55 ? 8 : 10;
  const size = Math.random() < .7 ? 4 : 6;
  return { x: snap(x + distance * nx) - (nx < 0 ? size : 0),
    y: snap(y + distance * ny) - (ny < 0 ? size : 0), size,
    ticks: 2 + Math.floor(Math.random() * 4) };
}

export default function PixelCommandBorder({ active, domain, focused, busy, children }) {
  const frame = useRef(null);
  const canvas = useRef(null);
  const state = useRef({ focused, busy });
  const redraw = useRef(null);
  useLayoutEffect(() => {
    state.current = { focused, busy };
    redraw.current?.();
  }, [focused, busy]);

  useLayoutEffect(() => {
    if (!active) return;
    const node = canvas.current;
    const ctx = node.getContext('2d');
    if (!ctx) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const colors = INK[domain] || INK.news;
    let width = 0;
    let height = 0;
    let rail;
    let clock;
    let tick = 0;
    let phase = 0;
    let sparks = [];
    let glitch;

    function paint(advance = false) {
      if (!rail || document.hidden) return;
      const { focused, busy } = state.current;
      const quiet = reduced.matches;
      if (advance && !quiet) {
        tick += 1;
        phase += busy ? 4.5 : 3.1;
      }
      const a = Math.floor(rail.size * .13 + phase);
      const b = Math.floor(rail.size * .72 - phase * .63);
      ctx.clearRect(0, 0, width + BLEED * 2, height + BLEED * 2);
      packet(ctx, rail, a, 1, false, colors, focused || busy);
      packet(ctx, rail, b, -1, true, colors, focused || busy);
      if (advance && !quiet) {
        sparks = sparks.filter(item => --item.ticks > 0);
        const rate = busy ? .91 : focused ? .63 : .31;
        for (const [head, direction] of [[a, 1], [b, -1]]) {
          if (Math.random() < rate) sparks.push(spark(rail, head, direction));
        }
        if (busy && tick % 2 === 0) {
          const horizontal = Math.floor(Math.random() * rail.right);
          sparks.push(spark(rail, horizontal, 1), spark(rail, rail.right + rail.down + horizontal, -1));
        }
        if (tick % (busy ? 5 : 11) === 0) {
          glitch = { start: Math.floor(Math.random() * rail.size), size: 2 + Math.floor(Math.random() * 3), until: tick + 2 };
        }
      }
      if (!quiet && glitch && tick < glitch.until) {
        for (let index = 0; index < glitch.size; index += 1) {
          const [x, y] = rail.point(glitch.start + index);
          rectangle(ctx, index % 2 ? colors.ink : colors.core, x, y, 4, 4);
        }
      }
      for (const item of quiet ? [] : sparks) {
        rectangle(ctx, item.ticks === 1 ? colors.dark : colors.head,
          Math.max(1, Math.min(width + BLEED * 2 - item.size - 1, item.x)),
          Math.max(1, Math.min(height + BLEED * 2 - item.size - 1, item.y)), item.size, item.size);
      }
      brackets(ctx, width, height, colors, focused ? 2 : 0, busy && tick % 4 < 2);
    }

    function resize() {
      const rect = frame.current.getBoundingClientRect();
      width = Math.round(rect.width);
      height = Math.round(rect.height);
      const scale = Math.max(1, Math.round(window.devicePixelRatio || 1));
      const cssWidth = width + BLEED * 2;
      const cssHeight = height + BLEED * 2;
      node.width = cssWidth * scale;
      node.height = cssHeight * scale;
      node.style.width = cssWidth + 'px';
      node.style.height = cssHeight + 'px';
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.imageSmoothingEnabled = false;
      rail = perimeter(width, height);
      paint();
    }

    function schedule() {
      clearTimeout(clock);
      if (!document.hidden && !reduced.matches) {
        clock = window.setTimeout(() => {
          paint(true);
          schedule();
        }, state.current.busy ? 1000 / 18 : 1000 / 11);
      }
    }

    function refresh() {
      if (reduced.matches) phase = 0;
      paint();
      schedule();
    }

    redraw.current = refresh;
    resize();
    schedule();
    const observer = new ResizeObserver(resize);
    observer.observe(frame.current);
    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', refresh);
    reduced.addEventListener('change', refresh);
    return () => {
      redraw.current = null;
      clearTimeout(clock);
      observer.disconnect();
      window.removeEventListener('resize', resize);
      document.removeEventListener('visibilitychange', refresh);
      reduced.removeEventListener('change', refresh);
    };
  }, [active, domain]);

  return <div className="pixel-command-frame" ref={frame}>
    {children}
    {active && <canvas className="pixel-command-border" aria-hidden="true" ref={canvas} />}
  </div>;
}
