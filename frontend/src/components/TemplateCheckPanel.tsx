import type { ReactNode } from "react";
import { FiAlertCircle, FiChevronDown, FiX } from "react-icons/fi";
import type { LayoutEditorNotice, LayoutWorkflowStep } from "./LayoutEditor";

/**
 * The 確認事項 menu of the template settings. 要対応 lists what stays until it is fixed
 * (failed requests, settings that contradict each other); 未設定 lists what the steps fill in,
 * shown as how many are left before the template can be made.
 */

/** Editor notices that the steps fill in as the work goes on. */
const UNSET_NOTICE_KEYS = new Set(["no-meaning", "records", "identity", "document-name"]);

export function isUnsetEditorNotice(notice: LayoutEditorNotice) {
  return UNSET_NOTICE_KEYS.has(notice.key);
}

/** Of the server's warnings, only the count of input boxes without a reading target is 未設定. */
export function isUnsetMappingWarning(warning: string) {
  return warning.startsWith("読み取る内容が未設定の記入欄が");
}

/** 「あと3つで作成できます」 */
export function remainingText(count: number, verb: string) {
  return `あと${count}${count < 10 ? "つ" : "個"}で${verb}できます`;
}

export type CheckStep = { id: LayoutWorkflowStep; shortTitle: string };
export type CheckError = { key: string; text: string; action?: { label: string; run: () => void } };
export type CheckEntry = {
  key: string;
  text: string;
  step: LayoutWorkflowStep | null;
  /** More than one box is selected together on moving. */
  selectCount?: number;
  onMove: () => void;
  extra?: ReactNode;
};

export function TemplateCheckPanel({
  errors,
  required,
  unset,
  steps,
  currentStep,
  verb,
  expanded,
  onToggle,
  moveDisabled,
  onDismissError,
}: {
  errors: CheckError[];
  required: CheckEntry[];
  unset: CheckEntry[];
  steps: readonly CheckStep[];
  currentStep: LayoutWorkflowStep;
  /** 「作成」 or 「反映」, as on the button that finishes the template. */
  verb: string;
  expanded: boolean;
  onToggle: () => void;
  moveDisabled: boolean;
  onDismissError: (key: string) => void;
}) {
  const requiredCount = errors.length + required.length;
  const currentIndex = steps.findIndex((step) => step.id === currentStep);
  const entry = (item: CheckEntry, unsetEntry: boolean) => {
    const index = steps.findIndex((step) => step.id === item.step);
    const target = index < 0 ? null : steps[index];
    const later = unsetEntry && index > currentIndex;
    return (
      <li key={item.key} className={later ? "is-later" : undefined}>
        {target ? (
          <button type="button" className="mapping-warning-action" disabled={moveDisabled} onClick={item.onMove}>
            <span>{item.text}</span>
            <small>{moveDisabled
              ? "現在の処理が完了するまで移動できません。"
              : later
                ? `Step ${index + 1} で設定します`
                : (item.selectCount ?? 0) > 1
                  ? `Step ${index + 1}「${target.shortTitle}」で${item.selectCount}件を選択`
                  : `Step ${index + 1}「${target.shortTitle}」へ移動`}</small>
          </button>
        ) : <span className="mapping-warning-message">{item.text}</span>}
        {item.extra}
      </li>
    );
  };
  return (
    <aside className={`mapping-warning-panel${errors.length ? " has-error" : ""}`} aria-label="テンプレート設定の確認事項">
      {/* The list is usually closed, so a new failure is read out here. */}
      <span className="sr-only" role="alert">{errors[0]?.text ?? ""}</span>
      <button
        type="button"
        className="mapping-warning-toggle"
        aria-expanded={expanded}
        aria-controls="mapping-warning-list"
        onClick={onToggle}
      >
        <FiAlertCircle aria-hidden="true" />
        <strong>確認事項</strong>
        <span aria-live="polite" aria-atomic="true">
          {requiredCount > 0 && <span className="mapping-warning-count" aria-label={`要対応 ${requiredCount}件`}>{requiredCount}件</span>}
        </span>
        <FiChevronDown className="mapping-warning-chevron" aria-hidden="true" />
      </button>
      {expanded && (
        <div className="mapping-warning-list" id="mapping-warning-list">
          {requiredCount > 0 && (
            <section className="check-group" aria-labelledby="check-group-required">
              <h3 id="check-group-required">要対応</h3>
              <ul>
                {errors.map((item) => (
                  <li key={`error:${item.key}`} className="mapping-warning-error">
                    <span className="mapping-warning-message">{item.text}</span>
                    {item.action ? (
                      <button type="button" className="secondary compact" disabled={moveDisabled} onClick={item.action.run}>
                        {item.action.label}
                      </button>
                    ) : (
                      <button type="button" className="mapping-warning-dismiss" aria-label="このエラーを閉じる"
                        onClick={() => onDismissError(item.key)}><FiX aria-hidden="true" /></button>
                    )}
                  </li>
                ))}
                {required.map((item) => entry(item, false))}
              </ul>
            </section>
          )}
          {unset.length > 0 && (
            <section className="check-group is-unset" aria-labelledby="check-group-unset">
              <h3 id="check-group-unset">未設定<span className="check-remaining">{remainingText(unset.length, verb)}</span></h3>
              <ul>{unset.map((item) => entry(item, true))}</ul>
            </section>
          )}
        </div>
      )}
    </aside>
  );
}
