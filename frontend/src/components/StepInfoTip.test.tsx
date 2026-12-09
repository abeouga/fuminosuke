import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StepInfoTip } from "./StepInfoTip";

afterEach(cleanup);

function renderStep(onStep = vi.fn()) {
  render(<div>
    <div className="layout-wizard-step">
      <button type="button" onClick={onStep}>欄の種類</button>
      <StepInfoTip label="欄の種類" text="枠ごとに種類を選びます。" />
    </div>
    <p>外側</p>
  </div>);
  return { onStep, info: screen.getByRole("button", { name: "「欄の種類」の説明" }) };
}

it("shows the step's explanation while a mouse is over the 「i」", () => {
  const { info } = renderStep();
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  fireEvent.pointerEnter(info, { pointerType: "mouse" });
  expect(screen.getByRole("tooltip")).toHaveTextContent("枠ごとに種類を選びます。");
  expect(info).toHaveAccessibleDescription("枠ごとに種類を選びます。");
  fireEvent.pointerLeave(info, { pointerType: "mouse" });
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
});

it("opens on a press without changing the step, and closes on a second press", () => {
  const { info, onStep } = renderStep();
  fireEvent.click(info);
  expect(screen.getByRole("tooltip")).toHaveTextContent("枠ごとに種類を選びます。");
  expect(onStep).not.toHaveBeenCalled();
  fireEvent.click(info);
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
});

it("closes when the page is pressed elsewhere or Esc is pressed", () => {
  const { info } = renderStep();
  fireEvent.click(info);
  fireEvent.pointerDown(screen.getByText("外側"));
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  fireEvent.click(info);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
});

it("places the explanation on the page, outside the step row that may scroll and clip it", () => {
  const { info } = renderStep();
  fireEvent.click(info);
  const tip = screen.getByRole("tooltip");
  expect(tip.parentElement).toBe(document.body);
  expect(info.closest(".layout-wizard-step")).not.toContainElement(tip);
});
