import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { LayoutDefinition } from "../types";
import { LayoutEditor } from "./LayoutEditor";

const layout: LayoutDefinition = { canonicalWidth: 400, canonicalHeight: 300, relations: [], warnings: [],
  detector: "test", ocrAvailable: false, allowCrossAxisLabels: true, cells: [
  { id: "c1", role: "label", source: "manual", text: "名号",
    x: 10, y: 10, width: 40, height: 30, confidence: 1, textConfidence: null },
] };
beforeEach(() => {
  vi.stubGlobal("PointerEvent", MouseEvent);
  vi.stubGlobal("Image", class {
    onload: (() => void) | null = null;
    set src(_value: string) { this.onload?.(); }
  });
  const context = new Proxy({ measureText: () => ({ width: 20 }) }, {
    get: (target, property) => Reflect.get(target, property) ?? vi.fn(),
    set: (target, property, value) => Reflect.set(target, property, value),
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as CanvasRenderingContext2D);
});
afterEach(() => {
  cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals();
  // jsdom has no element scrolling; one test adds it.
  delete (HTMLElement.prototype as Partial<HTMLElement>).scrollTo;
});

const stage = () => document.querySelector<HTMLElement>(".layout-canvas-stage")!;

test("the secondary tools change the size of the form image and return it to the preview width", () => {
  render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} workflowStep="classify" />);
  fireEvent.click(screen.getByText("補助操作"));
  const zoom = screen.getByRole("group", { name: "帳票の表示の大きさ" });

  expect(stage().style.width).toBe("100%");
  expect(within(zoom).getByText("100%")).toBeInTheDocument();
  expect(within(zoom).getByRole("button", { name: "幅に合わせる" })).toBeDisabled();

  fireEvent.click(within(zoom).getByRole("button", { name: "縮小" }));
  fireEvent.click(within(zoom).getByRole("button", { name: "縮小" }));
  expect(stage().style.width).toBe("75%");
  expect(within(zoom).getByText("75%")).toBeInTheDocument();

  fireEvent.click(within(zoom).getByRole("button", { name: "幅に合わせる" }));
  expect(stage().style.width).toBe("100%");

  fireEvent.click(within(zoom).getByRole("button", { name: "拡大" }));
  expect(stage().style.width).toBe("125%");
  // The other secondary tools stay in this step.
  expect(screen.getByRole("button", { name: "枠を再検出" })).toBeInTheDocument();
});

test("the zoom cannot go past its smallest size", () => {
  render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} workflowStep="classify" />);
  fireEvent.click(screen.getByText("補助操作"));
  const zoomOut = screen.getByRole("button", { name: "縮小" });
  for (let index = 0; index < 10; index += 1) fireEvent.click(zoomOut);
  expect(stage().style.width).toBe("25%");
  expect(zoomOut).toBeDisabled();
});

test("moving from a warning to its box centres the box at the enlarged size", () => {
  const withInput: LayoutDefinition = { ...layout, cells: [...layout.cells,
    { id: "i1", role: "input", source: "manual", text: "", x: 300, y: 200, width: 40, height: 30, confidence: 1, textConfidence: null },
  ] };
  // The preview is shown at twice the fit size: the 400×300 page is 800×600 on screen,
  // inside a 400×300 scroll area whose content starts 8px in (padding).
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.id === "layout-mapping-canvas") return { left: 100, top: 50, width: 800, height: 600 } as DOMRect;
    if (this.classList.contains("mapping-canvas-wrap")) return { left: 92, top: 42, width: 400, height: 300 } as DOMRect;
    return { left: 0, top: 0, width: 0, height: 0 } as DOMRect;
  });
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
    return this.classList.contains("mapping-canvas-wrap") ? 400 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.classList.contains("mapping-canvas-wrap") ? 300 : 0;
  });
  const scrollTo = vi.fn();
  HTMLElement.prototype.scrollTo = scrollTo as unknown as HTMLElement["scrollTo"];

  render(<LayoutEditor source="preview.png" initialLayout={withInput} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} workflowStep="meaning" focusRequest={{ requestId: 1, cellId: "i1", purpose: "meaning-cell" }} />);

  // Box centre (320, 215) of 400×300 → (640, 430) on the canvas, +8 padding, minus half the area.
  expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ left: 8 + 640 - 200, top: 8 + 430 - 150 }));
});

test("in the step that chooses the boxes for telling documents apart, the secondary tools show only the zoom", () => {
  render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} workflowStep="identity" />);
  fireEvent.click(screen.getByText("補助操作"));

  expect(screen.getByRole("group", { name: "帳票の表示の大きさ" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "枠を再検出" })).not.toBeInTheDocument();
  expect(screen.queryByText("消しゴム")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "縮小" }));
  expect(stage().style.width).toBe("90%");
});
