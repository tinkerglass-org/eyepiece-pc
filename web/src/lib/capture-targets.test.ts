import { describe, expect, it } from "vitest";
import {
  captureTargets,
  currentSelection,
  filterTargets,
  isSelected,
  selectionFor,
  selectionLabel,
  targetDetail,
  targetKey,
  targetTitle,
  validThumbnail,
  type CaptureTarget,
} from "./capture-targets";

const display = (id: number): CaptureTarget => ({
  window: false,
  id,
  title: "",
  application: "",
  width: 3440,
  height: 1440,
  onScreen: true,
});
const window = (id: number, application: string, title: string, onScreen = true): CaptureTarget => ({
  window: true,
  id,
  title,
  application,
  width: 920,
  height: 436,
  onScreen,
});

const main = display(3);
const second = display(7);
const finder = window(28257, "Finder", "eyepiece-pc");
const notes = window(30089, "Notes", "All iCloud", false);
const targets = [main, second, finder, notes];

describe("capture targets", () => {
  it("fills in fields protobuf leaves out", () => {
    expect(captureTargets([{ id: 3, width: 10, height: 5, onScreen: true }, { window: true, id: 9 }])).toEqual([
      { window: false, id: 3, title: "", application: "", width: 10, height: 5, onScreen: true },
      { window: true, id: 9, title: "", application: "", width: 0, height: 0, onScreen: false },
    ]);
    expect(captureTargets(undefined)).toEqual([]);
  });

  it("keeps a display and a window with the same ID apart", () => {
    expect(targetKey(display(3))).not.toBe(targetKey(window(3, "A", "B")));
  });

  it("reads the saved settings", () => {
    expect(currentSelection({})).toEqual({ display_id: null, window_id: null });
    expect(currentSelection({ display_id: "7", window_id: 28257 })).toEqual({ display_id: 7, window_id: 28257 });
    expect(currentSelection({ display_id: "", window_id: "x" })).toEqual({ display_id: null, window_id: null });
    expect(currentSelection({ display_id: 0 })).toEqual({ display_id: 0, window_id: null });
  });

  it("stores the first display as the default and clears the other setting", () => {
    expect(selectionFor(main, targets)).toEqual({ display_id: null, window_id: null });
    expect(selectionFor(second, targets)).toEqual({ display_id: 7, window_id: null });
    expect(selectionFor(finder, targets)).toEqual({ display_id: null, window_id: 28257 });
  });

  it("marks exactly the captured target", () => {
    const selected = (selection: { display_id: number | null; window_id: number | null }) =>
      targets.filter((target) => isSelected(target, selection, targets));
    expect(selected({ display_id: null, window_id: null })).toEqual([main]);
    expect(selected({ display_id: 7, window_id: null })).toEqual([second]);
    expect(selected({ display_id: 7, window_id: 28257 })).toEqual([finder]);
    expect(selected({ display_id: null, window_id: 1 })).toEqual([]);
  });

  it("names targets", () => {
    expect(targetTitle(main, targets)).toBe("Display 1");
    expect(targetTitle(second, targets)).toBe("Display 2");
    expect(targetTitle(main, [main, finder])).toBe("Entire screen");
    expect(targetTitle(finder, targets)).toBe("eyepiece-pc");
    expect(targetDetail(main)).toBe("3440×1440 · ID 3");
    expect(targetDetail(finder)).toBe("Finder · 920×436");
    expect(targetDetail(notes)).toBe("Notes · 920×436 · not on screen");
  });

  it("labels the saved selection before and after the targets are listed", () => {
    expect(selectionLabel({ display_id: null, window_id: null }, undefined)).toBe("Entire screen");
    expect(selectionLabel({ display_id: 7, window_id: null }, undefined)).toBe("Display ID 7");
    expect(selectionLabel({ display_id: 7, window_id: null }, targets)).toBe("Display 2");
    expect(selectionLabel({ display_id: 9, window_id: null }, targets)).toBe("Display ID 9 (not connected)");
    expect(selectionLabel({ display_id: null, window_id: 28257 }, undefined)).toBe("Window 28257");
    expect(selectionLabel({ display_id: null, window_id: 28257 }, targets)).toBe("Finder: eyepiece-pc");
    expect(selectionLabel({ display_id: null, window_id: 5 }, targets)).toBe("Window 5 (closed)");
  });

  it("filters by every word, in titles and application names", () => {
    expect(filterTargets(targets, "  ")).toEqual(targets);
    expect(filterTargets(targets, "finder")).toEqual([finder]);
    expect(filterTargets(targets, "ICLOUD notes")).toEqual([notes]);
    expect(filterTargets(targets, "display 2")).toEqual([second]);
    expect(filterTargets(targets, "finder notes")).toEqual([]);
  });

  it("accepts only complete thumbnails", () => {
    expect(validThumbnail(4, 2, 32)).toBe(true);
    expect(validThumbnail(4, 2, 31)).toBe(false);
    expect(validThumbnail(0, 2, 0)).toBe(false);
    expect(validThumbnail(1.5, 2, 12)).toBe(false);
  });
});
