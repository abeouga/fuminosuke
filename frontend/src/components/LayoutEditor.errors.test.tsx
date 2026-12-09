import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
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
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

async function detect() {
  fireEvent.click(screen.getByText("補助操作"));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "枠を再検出" })); });
}

test("a failed request goes to the page's list, and its success clears it", async () => {
  const onErrorChange = vi.fn();
  const onDetect = vi.fn().mockRejectedValueOnce(new Error("枠の検出に失敗しました。")).mockResolvedValueOnce(layout);
  render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={onDetect} onErrorChange={onErrorChange} workflowStep="classify" />);

  await detect();
  expect(onErrorChange).toHaveBeenLastCalledWith("detect", "「枠を再検出」を完了できませんでした。枠の検出に失敗しました。");
  expect(screen.queryByText(/枠の検出に失敗しました/)).not.toBeInTheDocument();

  await detect();
  expect(onErrorChange).toHaveBeenLastCalledWith("detect", null);
});

test("a finished request shows no message floating over the page", async () => {
  const onDetect = vi.fn().mockResolvedValueOnce(layout);
  const { container } = render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={onDetect} onErrorChange={vi.fn()} workflowStep="classify" />);

  await detect();
  expect(onDetect).toHaveBeenCalledOnce();
  expect(screen.queryByText(/個の枠を検出しました/)).not.toBeInTheDocument();
  expect(container.querySelector(".layout-status-slot")).toBeNull();
});

test("when no box can be chosen for checking, the list points to the step that makes one", () => {
  const onNoticesChange = vi.fn();
  render(<LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} onNoticesChange={onNoticesChange} workflowStep="identity" />);

  expect(onNoticesChange.mock.lastCall?.[0]).toContainEqual(expect.objectContaining({ key: "identity", step: "meaning" }));
  expect(screen.getByText("選べる欄はまだありません。")).toBeInTheDocument();
});
