/**
 * Display size of the form preview in the template editor.
 *
 * 1 means "fit to the width of the preview area"; the canvas keeps its pixel size
 * (the page image size) and only its CSS width changes, so every pointer conversion
 * that divides by getBoundingClientRect() stays correct at any zoom.
 */
export const PREVIEW_ZOOM_STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.25, 1.5, 2, 3] as const;
export const PREVIEW_ZOOM_FIT_WIDTH = 1;
export const PREVIEW_ZOOM_MIN = PREVIEW_ZOOM_STEPS[0];
export const PREVIEW_ZOOM_MAX = PREVIEW_ZOOM_STEPS[PREVIEW_ZOOM_STEPS.length - 1];

/** The next step out (-1) or in (+1); stays at the end of the range. */
export function stepPreviewZoom(current: number, direction: -1 | 1): number {
  if (direction > 0) return PREVIEW_ZOOM_STEPS.find(step => step > current + 1e-6) ?? PREVIEW_ZOOM_MAX;
  return [...PREVIEW_ZOOM_STEPS].reverse().find(step => step < current - 1e-6) ?? PREVIEW_ZOOM_MIN;
}

export function formatPreviewZoom(zoom: number): string {
  return `${Math.round(zoom * 100)}%`;
}

type Rect = { left: number; top: number; width: number; height: number };

/** A scroll container, read from the DOM so the functions below stay pure. */
export type ScrollViewport = {
  rect: Pick<Rect, "left" | "top">;
  clientLeft: number;
  clientTop: number;
  clientWidth: number;
  clientHeight: number;
  scrollLeft: number;
  scrollTop: number;
};

export function readScrollViewport(element: HTMLElement): ScrollViewport {
  const rect = element.getBoundingClientRect();
  return {
    rect: { left: rect.left, top: rect.top },
    clientLeft: element.clientLeft,
    clientTop: element.clientTop,
    clientWidth: element.clientWidth,
    clientHeight: element.clientHeight,
    scrollLeft: element.scrollLeft,
    scrollTop: element.scrollTop,
  };
}

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

/** Where the middle of the visible area falls on the canvas, as 0–1 of its size. */
export function visibleCenterFraction(viewport: ScrollViewport, canvas: Rect): { x: number; y: number } {
  const centerX = viewport.rect.left + viewport.clientLeft + viewport.clientWidth / 2;
  const centerY = viewport.rect.top + viewport.clientTop + viewport.clientHeight / 2;
  return {
    x: canvas.width > 0 ? clamp01((centerX - canvas.left) / canvas.width) : 0.5,
    y: canvas.height > 0 ? clamp01((centerY - canvas.top) / canvas.height) : 0.5,
  };
}

/**
 * The scroll position that puts a point of the canvas (0–1 of its size) in the middle
 * of the visible area. It accounts for the canvas offset inside the scroll content
 * (padding, and centring when the canvas is narrower than the area).
 */
export function scrollToCenterFraction(
  viewport: ScrollViewport,
  canvas: Rect,
  fraction: { x: number; y: number },
): { left: number; top: number } {
  const canvasLeft = canvas.left - viewport.rect.left - viewport.clientLeft + viewport.scrollLeft;
  const canvasTop = canvas.top - viewport.rect.top - viewport.clientTop + viewport.scrollTop;
  return {
    left: Math.max(0, canvasLeft + fraction.x * canvas.width - viewport.clientWidth / 2),
    top: Math.max(0, canvasTop + fraction.y * canvas.height - viewport.clientHeight / 2),
  };
}
