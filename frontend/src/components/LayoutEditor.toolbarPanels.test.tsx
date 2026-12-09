import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useSingleOpenMenu } from "../hooks/useSingleOpenMenu";
import type { LayoutDefinition } from "../types";
import { LayoutEditor } from "./LayoutEditor";
import { TemplateCheckPanel } from "./TemplateCheckPanel";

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

const secondary = () => document.querySelector<HTMLDetailsElement>(".layout-secondary-tools")!;
const display = () => document.querySelector<HTMLDetailsElement>(".layout-display-settings")!;
const editor = (step: "classify" | "meaning" = "classify") => (
  <LayoutEditor source="preview.png" initialLayout={layout} targets={[]} onSave={vi.fn()}
    onDetect={vi.fn()} workflowStep={step} />
);

test("opening one toolbar panel closes the other", () => {
  render(editor());
  fireEvent.click(screen.getByText("補助操作"));
  expect(secondary().open).toBe(true);
  expect(display().open).toBe(false);

  fireEvent.click(screen.getByText("表示設定"));
  expect(secondary().open).toBe(false);
  expect(display().open).toBe(true);

  fireEvent.click(screen.getByText("表示設定"));
  expect(display().open).toBe(false);
});

test("a click outside the panel or Esc closes it, and the chosen mode stays", () => {
  render(editor());
  fireEvent.click(screen.getByText("補助操作"));
  // A click inside the panel keeps it open.
  fireEvent.pointerDown(screen.getByRole("button", { name: "消しゴム" }));
  fireEvent.click(screen.getByRole("button", { name: "消しゴム" }));
  expect(secondary().open).toBe(true);

  fireEvent.pointerDown(document.body);
  expect(secondary().open).toBe(false);
  expect(screen.getByText(/補助操作 · 消しゴム/)).toBeInTheDocument();

  fireEvent.click(screen.getByText(/補助操作/));
  expect(secondary().open).toBe(true);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(secondary().open).toBe(false);
  expect(screen.getByText(/補助操作 · 消しゴム/)).toBeInTheDocument();
});

test("changing the step closes the open panel", () => {
  const view = render(editor("classify"));
  fireEvent.click(screen.getByText("表示設定"));
  expect(display().open).toBe(true);
  view.rerender(editor("meaning"));
  expect(display().open).toBe(false);
});

function OtherMenu() {
  const [open, setOpen] = useState(false);
  useSingleOpenMenu("other", open, () => setOpen(false));
  return <button type="button" aria-expanded={open} onClick={() => setOpen(value => !value)}>他のメニュー</button>;
}

test("only one of the screen's menus is open at a time", () => {
  render(<>{editor()}<OtherMenu /></>);
  const other = screen.getByRole("button", { name: "他のメニュー" });
  fireEvent.click(screen.getByText("補助操作"));
  // Opened from the keyboard: no pointerdown reaches the document.
  act(() => other.click());
  expect(other).toHaveAttribute("aria-expanded", "true");
  expect(secondary().open).toBe(false);

  act(() => screen.getByText("表示設定").click());
  expect(display().open).toBe(true);
  expect(other).toHaveAttribute("aria-expanded", "false");
});

/** The 確認事項 menu, wired to the single-open rule the same way as the template page. */
function CheckMenu() {
  const [open, setOpen] = useState(false);
  useSingleOpenMenu("mapping-warnings", open, () => setOpen(false));
  return <TemplateCheckPanel errors={[{ key: "save", text: "保存できませんでした。" }]} required={[]} unset={[]}
    steps={[{ id: "classify", shortTitle: "欄の種類" }]} currentStep="classify" verb="作成"
    expanded={open} onToggle={() => setOpen(value => !value)} moveDisabled={false} onDismissError={vi.fn()} />;
}

test("opening a toolbar panel closes the 確認事項 menu, and opening the menu closes the panel", () => {
  render(<>{editor()}<CheckMenu /></>);
  const checks = screen.getByRole("button", { name: /確認事項/ });
  fireEvent.click(checks);
  expect(checks).toHaveAttribute("aria-expanded", "true");

  act(() => screen.getByText("補助操作").click());
  expect(secondary().open).toBe(true);
  expect(checks).toHaveAttribute("aria-expanded", "false");

  act(() => checks.click());
  expect(checks).toHaveAttribute("aria-expanded", "true");
  expect(secondary().open).toBe(false);
});
