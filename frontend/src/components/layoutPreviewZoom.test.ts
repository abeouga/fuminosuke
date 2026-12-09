import { describe, expect, it } from "vitest";
import {
  PREVIEW_ZOOM_MAX,
  PREVIEW_ZOOM_MIN,
  formatPreviewZoom,
  scrollToCenterFraction,
  stepPreviewZoom,
  visibleCenterFraction,
  type ScrollViewport,
} from "./layoutPreviewZoom";

describe("stepPreviewZoom", () => {
  it("moves one step out or in from the fit-to-width size", () => {
    expect(stepPreviewZoom(1, -1)).toBe(0.9);
    expect(stepPreviewZoom(1, 1)).toBe(1.25);
  });

  it("stays at the ends of the range", () => {
    expect(stepPreviewZoom(PREVIEW_ZOOM_MIN, -1)).toBe(PREVIEW_ZOOM_MIN);
    expect(stepPreviewZoom(PREVIEW_ZOOM_MAX, 1)).toBe(PREVIEW_ZOOM_MAX);
  });

  it("goes to the nearest step from a size between steps", () => {
    expect(stepPreviewZoom(0.8, -1)).toBe(0.75);
    expect(stepPreviewZoom(0.8, 1)).toBe(0.9);
  });
});

it("shows the zoom as a whole percentage", () => {
  expect(formatPreviewZoom(1)).toBe("100%");
  expect(formatPreviewZoom(0.67)).toBe("67%");
  expect(formatPreviewZoom(1.25)).toBe("125%");
});

// A 400×300 visible area with a 2px border, scrolled to (100, 50).
const viewport: ScrollViewport = {
  rect: { left: 10, top: 20 },
  clientLeft: 2,
  clientTop: 2,
  clientWidth: 400,
  clientHeight: 300,
  scrollLeft: 100,
  scrollTop: 50,
};

describe("visible centre and scroll position", () => {
  it("finds the part of the canvas in the middle of the visible area", () => {
    // The canvas starts 8px into the content (padding), so it sits at 10+2+8-100 on screen.
    const canvas = { left: -80, top: -20, width: 800, height: 600 };
    expect(visibleCenterFraction(viewport, canvas)).toEqual({ x: (212 - -80) / 800, y: (172 - -20) / 600 });
  });

  it("brings the same part of the page back to the middle after the canvas is resized", () => {
    const before = { left: -80, top: -20, width: 800, height: 600 };
    const anchor = visibleCenterFraction(viewport, before);
    // Doubled in size; the browser keeps the scroll position, so the canvas has not moved yet.
    const after = { left: -80, top: -20, width: 1600, height: 1200 };
    const target = scrollToCenterFraction(viewport, after, anchor);
    const scrolled = { ...viewport, scrollLeft: target.left, scrollTop: target.top };
    const moved = {
      ...after,
      left: after.left - (target.left - viewport.scrollLeft),
      top: after.top - (target.top - viewport.scrollTop),
    };
    const center = visibleCenterFraction(scrolled, moved);
    expect(center.x).toBeCloseTo(anchor.x, 6);
    expect(center.y).toBeCloseTo(anchor.y, 6);
  });

  it("counts the offset of a narrower, centred canvas and never scrolls before the start", () => {
    const top = { ...viewport, scrollLeft: 0, scrollTop: 0 };
    const centred = { left: 10 + 2 + 100, top: 20 + 2 + 8, width: 200, height: 150 };
    expect(scrollToCenterFraction(top, centred, { x: 0.5, y: 0.5 })).toEqual({ left: 0, top: 0 });
    const tall = { left: 112, top: 30, width: 200, height: 2000 };
    expect(scrollToCenterFraction(top, tall, { x: 0.5, y: 0.5 }).top).toBe(8 + 1000 - 150);
  });
});
