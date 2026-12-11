import { describe, expect, it } from "vitest";

import type { LayoutCell, LayoutDefinition } from "../types";
import { meaningLinkLaneCells, meaningLinkRole, readPrintedNumbers } from "./layoutEditorMeaning";

const cell = (id: string, role: LayoutCell["role"], x: number, y: number, width = 54, height = 50): LayoutCell => ({
  id, role, x, y, width, height, confidence: 1, text: "", textConfidence: 1, source: "manual",
} as LayoutCell);

// A column of printed numbers 1-10 under the 「産歴」 heading, next to the write-in boxes of 「分娩年月日」.
const heading = cell("parity_label", "label", 142, 1081);
const numbers = Array.from({ length: 10 }, (_, index) => cell(`parity_${index + 1}`, "record_key_cell", 143, 1131 + index * 50));
const birthDates = Array.from({ length: 10 }, (_, index) => cell(`birth_${index + 1}`, "input", 197, 1131 + index * 50, 152));
const center = (target: LayoutCell) => ({ x: target.x + target.width / 2, y: target.y + target.height / 2 });

describe("linking a heading to printed numbers", () => {
  it("links a printed number as a write-in box", () => {
    expect(meaningLinkRole(cell("a", "record_key_cell", 0, 0))).toBe("input");
    expect(meaningLinkRole(cell("b", "column_key_cell", 0, 0))).toBe("input");
    expect(meaningLinkRole(cell("c", "input", 0, 0))).toBe("input");
    expect(meaningLinkRole(cell("d", "mark", 0, 0))).toBe("mark");
    expect(meaningLinkRole(cell("e", "label", 0, 0))).toBeNull();
    expect(meaningLinkRole(cell("f", "ignored", 0, 0))).toBeNull();
  });

  it("takes every printed number in the column the line is drawn down", () => {
    const cells = [...numbers, ...birthDates];
    const linked = meaningLinkLaneCells(center(heading), center(numbers[9]), cells, numbers[9]);
    expect(linked.map(target => target.id)).toEqual(numbers.map(target => target.id));
  });

  it("reads the linked numbers as write-in boxes and stops keying rows with them", () => {
    const layout = {
      cells: [heading, ...numbers, cell("other_number", "record_key_cell", 600, 1131)],
      relations: [],
      recordSections: [{
        id: "section", title: "明細", collectionPath: "genericRecords.a", recordType: "generic",
        recordLabelCellIds: [], parentLabelCellId: null, rowKeyStrategy: "printed",
        rowKeyCellIds: ["parity_1", "parity_2"], includeEmptyRows: false, source: "manual",
      }],
      recordGroups: [{ id: "row1", sectionId: "section", recordKeyCellId: "parity_1" }],
    } as unknown as LayoutDefinition;
    const read = readPrintedNumbers(layout, new Set(numbers.map(target => target.id)));
    expect(read.cells.filter(target => target.role === "input").map(target => target.id))
      .toEqual(numbers.map(target => target.id));
    expect(read.cells.find(target => target.id === "other_number")?.role).toBe("record_key_cell");
    expect(read.recordSections?.[0]).toMatchObject({ rowKeyCellIds: [], rowKeyStrategy: "position" });
    expect(read.recordGroups?.[0].recordKeyCellId).toBeNull();
  });

  it("leaves a layout without linked printed numbers as it is", () => {
    const layout = { cells: [heading, ...birthDates], relations: [] } as unknown as LayoutDefinition;
    expect(readPrintedNumbers(layout, new Set(["birth_1"]))).toBe(layout);
  });
});
