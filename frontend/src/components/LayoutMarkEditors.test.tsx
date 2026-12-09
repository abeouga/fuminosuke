import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { LayoutCell, LayoutMarkSet } from "../types";
import { MarkBulkEditor, MarkCellEditor } from "./LayoutMarkEditors";

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
afterEach(cleanup);

const cell = (id: string, markSets?: LayoutMarkSet[]): LayoutCell => ({
  id, role: "mark", x: 0, y: 0, width: 200, height: 40, confidence: 1, text: "",
  textConfidence: null, source: "manual", markSets,
} as LayoutCell);

const markSet = (
  recognitionMode: LayoutMarkSet["recognitionMode"],
  selectionMode: LayoutMarkSet["selectionMode"],
  labels: string[],
): LayoutMarkSet => ({
  id: "set-1", targetPath: "", recognitionMode, selectionMode,
  options: labels.map((label, index) => ({ id: `o${index}`, label, value: label, x: index * 50, y: 0, width: 40, height: 40 })),
});

const renderCellEditor = (set: LayoutMarkSet, onChange = vi.fn()) => {
  render(<MarkCellEditor cell={cell("c1", [set])} sets={[set]} targets={[]} source="data:image/png;base64," canonicalWidth={200}
    canonicalHeight={40} onChange={onChange} hideTarget />);
  return onChange;
};

it("sets whether a printed-choice box takes several marks with one checkbox", () => {
  const onChange = renderCellEditor(markSet("manual", "single", ["安産", "難産"]));

  const toggle = screen.getByRole("checkbox", { name: "複数選択を可能にする" });
  expect(toggle).not.toBeChecked();
  expect(screen.queryByText("選択数")).not.toBeInTheDocument();
  fireEvent.click(toggle);

  expect(onChange).toHaveBeenCalledWith([expect.objectContaining({ selectionMode: "multiple" })]);
});

it("drops the add field and the hint from a printed-choice box", () => {
  renderCellEditor(markSet("manual", "multiple", ["安産", "難産"]));

  expect(screen.getByRole("checkbox", { name: "複数選択を可能にする" })).toBeChecked();
  expect(screen.queryByRole("textbox", { name: "新しい選択肢" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "追加" })).not.toBeInTheDocument();
  expect(screen.queryByText(/件の選択肢。/)).not.toBeInTheDocument();
  expect(screen.queryByText(/画像を押すと拡大して/)).not.toBeInTheDocument();
  // The grips still reorder the list.
  expect(screen.getByLabelText("安産を並べ替える")).toBeInTheDocument();
});

it("says there are no choices instead of offering the checkbox when the box has none", () => {
  renderCellEditor(markSet("manual", "single", []));

  expect(screen.getByText("選択肢がありません。")).toBeInTheDocument();
  expect(screen.queryByRole("checkbox", { name: "複数選択を可能にする" })).not.toBeInTheDocument();
});

it.each([
  ["symbol", "新しい記号"],
  ["checklist", "新しい選択肢"],
] as const)("keeps the add field for %s boxes", (mode, name) => {
  renderCellEditor(markSet(mode, "single", ["○"]));

  expect(screen.getByRole("textbox", { name })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "追加" })).toBeInTheDocument();
});

it("shows mixed settings in the bulk editor and makes them all the same on a click", () => {
  const onApply = vi.fn();
  render(<MarkBulkEditor onApply={onApply} cells={[
    cell("a", [markSet("manual", "single", ["安産"])]),
    cell("b", [markSet("manual", "multiple", ["安産"])]),
  ]} />);

  const toggle = screen.getByRole("checkbox", { name: "複数選択を可能にする" });
  expect(toggle).toBePartiallyChecked();
  fireEvent.click(toggle);

  const [updates, note] = onApply.mock.calls[0];
  expect([...updates.values()].map((sets: LayoutMarkSet[]) => sets[0].selectionMode)).toEqual(["multiple", "multiple"]);
  expect(note).toBe("選択欄2件の複数選択を可能にしました。");
});

it("clears the multiple setting for every selected box", () => {
  const onApply = vi.fn();
  render(<MarkBulkEditor onApply={onApply} cells={[
    cell("a", [markSet("manual", "multiple", ["安産"])]),
    cell("b", [markSet("manual", "multiple", ["安産"])]),
  ]} />);

  const toggle = screen.getByRole("checkbox", { name: "複数選択を可能にする" });
  expect(toggle).toBeChecked();
  expect(toggle).not.toBePartiallyChecked();
  fireEvent.click(toggle);

  const [updates] = onApply.mock.calls[0];
  expect([...updates.values()].map((sets: LayoutMarkSet[]) => sets[0].selectionMode)).toEqual(["single", "single"]);
});
