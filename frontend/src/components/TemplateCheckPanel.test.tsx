import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  TemplateCheckPanel,
  isUnsetEditorNotice,
  isUnsetMappingWarning,
  remainingText,
  type CheckEntry,
  type CheckStep,
} from "./TemplateCheckPanel";

afterEach(cleanup);

const STEPS: CheckStep[] = [
  { id: "classify", shortTitle: "欄の種類" },
  { id: "meaning", shortTitle: "読み取る内容" },
  { id: "records", shortTitle: "繰り返し部分" },
  { id: "identity", shortTitle: "確認する欄" },
];

const entry = (key: string, text: string, step: CheckEntry["step"], onMove = vi.fn()): CheckEntry => ({ key, text, step, onMove });

function renderPanel(props: Partial<Parameters<typeof TemplateCheckPanel>[0]> = {}) {
  return render(<TemplateCheckPanel
    errors={[]}
    required={[]}
    unset={[]}
    steps={STEPS}
    currentStep="meaning"
    verb="作成"
    expanded
    onToggle={vi.fn()}
    moveDisabled={false}
    onDismissError={vi.fn()}
    {...props}
  />);
}

it("sorts the editor's notices and the server's warnings into 要対応 and 未設定", () => {
  const notice = (key: string) => ({ key, text: "", step: null });
  expect(["no-meaning", "records", "identity", "document-name"].map(key => isUnsetEditorNotice(notice(key)))).toEqual([true, true, true, true]);
  expect(isUnsetEditorNotice(notice("incomplete:分娩状況"))).toBe(false);
  expect(isUnsetEditorNotice(notice("unnamed-labels"))).toBe(false);
  expect(isUnsetMappingWarning("読み取る内容が未設定の記入欄が3個あります。すべて確認してからOCRを有効にしてください。")).toBe(true);
  expect(isUnsetMappingWarning("選択欄「性別」に選択肢がありません。")).toBe(false);
});

it("names the menu 確認事項 and counts only 要対応", () => {
  renderPanel({
    expanded: false,
    errors: [{ key: "save", text: "保存できませんでした。" }],
    unset: [entry("identity", "確認する欄を1つ以上選んでください。", "identity"), entry("document-name", "ファイル名に入れる欄を1つ以上選んでください。", "identity")],
  });
  const toggle = screen.getByRole("button", { name: /確認事項/ });
  expect(toggle).toHaveTextContent("1件");
  expect(toggle).not.toHaveTextContent("3件");
});

it("shows no count when only 未設定 is left", () => {
  renderPanel({ expanded: false, unset: [entry("identity", "確認する欄を1つ以上選んでください。", "identity")] });
  expect(screen.getByRole("button", { name: /確認事項/ })).not.toHaveTextContent("件");
});

it("lists 未設定 as how many are left, and fades a later step without hiding it", () => {
  const onMove = vi.fn();
  renderPanel({
    required: [entry("incomplete:性別", "選択欄「性別」に選択肢がありません。", "meaning")],
    unset: [
      entry("no-meaning", "記入欄または選択欄に、読み取る内容を設定してください。", "meaning"),
      entry("identity", "確認する欄を1つ以上選んでください。", "identity", onMove),
      entry("document-name", "ファイル名に入れる欄を1つ以上選んでください。", "identity"),
    ],
  });
  const required = screen.getByRole("region", { name: "要対応" });
  expect(within(required).getByText("選択欄「性別」に選択肢がありません。")).toBeInTheDocument();
  const unset = screen.getByRole("region", { name: /未設定/ });
  expect(unset).toHaveTextContent("あと3つで作成できます");
  const current = within(unset).getByRole("button", { name: /読み取る内容を設定してください/ });
  expect(current).toHaveTextContent("Step 2「読み取る内容」へ移動");
  expect(current.closest("li")).not.toHaveClass("is-later");
  const later = within(unset).getByRole("button", { name: /確認する欄を1つ以上/ });
  expect(later).toHaveTextContent("Step 4 で設定します");
  expect(later.closest("li")).toHaveClass("is-later");
  fireEvent.click(later);
  expect(onMove).toHaveBeenCalledTimes(1);
});

it("says 反映 for a template already in use", () => {
  expect(remainingText(2, "反映")).toBe("あと2つで反映できます");
  expect(remainingText(12, "作成")).toBe("あと12個で作成できます");
});
