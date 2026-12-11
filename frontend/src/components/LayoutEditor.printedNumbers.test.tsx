import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { LayoutCell, LayoutDefinition } from "../types";
import { LayoutEditor, type LayoutEditorHandle } from "./LayoutEditor";

const box = (id: string, role: LayoutCell["role"], x: number, y: number, text = ""): LayoutCell => ({
  id, role, x, y, width: 40, height: 30, confidence: 1, text, textConfidence: null, source: "manual",
});
// The 「産歴」 heading over the printed numbers 1-3, which the AI draft leaves unread as row numbers.
const initial: LayoutDefinition = { canonicalWidth: 400, canonicalHeight: 300, relations: [], warnings: [],
  detector: "test", ocrAvailable: false, allowCrossAxisLabels: true, cells: [
    box("parity", "label", 10, 10, "産歴"),
    ...[0, 1, 2].map(i => box(`number${i + 1}`, "record_key_cell", 10, 50 + i * 40)),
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
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test("a heading line links printed row numbers and reads them as write-in boxes", () => {
  const ref = createRef<LayoutEditorHandle>();
  render(<LayoutEditor ref={ref} source="preview.png" initialLayout={initial} targets={[]}
    onSave={vi.fn()} onDetect={vi.fn()} workflowStep="meaning" />);
  const element = screen.getByLabelText("帳票レイアウト編集キャンバス");
  vi.spyOn(element, "getBoundingClientRect").mockReturnValue({ x: 0, y: 0, left: 0, top: 0,
    right: 400, bottom: 300, width: 400, height: 300, toJSON: () => ({}) });
  fireEvent.click(screen.getByRole("button", { name: "意味付け" }));
  fireEvent.pointerDown(element, { clientX: 30, clientY: 25, button: 0, buttons: 1, pointerId: 1 });
  fireEvent.pointerUp(element, { clientX: 30, clientY: 145, button: 0, buttons: 0, pointerId: 1 });

  const linked = ref.current!.readAnalysisDraft()!;
  const numbers = linked.cells.filter(cell => cell.id.startsWith("number"));
  expect(numbers.map(cell => cell.role)).toEqual(["input", "input", "input"]);
  expect(linked.relations.filter(relation => relation.labelCellIds.includes("parity")).map(relation => relation.inputCellId).sort())
    .toEqual(["number1", "number2", "number3"]);

  fireEvent.click(screen.getByRole("button", { name: "意味づけを戻す" }));
  const undone = ref.current!.readAnalysisDraft()!;
  expect(undone.cells.filter(cell => cell.id.startsWith("number")).map(cell => cell.role))
    .toEqual(["record_key_cell", "record_key_cell", "record_key_cell"]);
  expect(undone.relations).toEqual([]);
});
