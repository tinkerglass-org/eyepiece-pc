/** A display or window that the macOS backend can capture, as listed by `ListCaptureTargets`. */
export type CaptureTarget = {
  window: boolean;
  id: number;
  title: string;
  application: string;
  width: number;
  height: number;
  onScreen: boolean;
};

/** The two settings that select what ScreenCaptureKit captures; a window wins over a display. */
export type CaptureSelection = { display_id: number | null; window_id: number | null };

type WireTarget = {
  window?: boolean | null;
  id?: number | null;
  title?: string | null;
  application?: string | null;
  width?: number | null;
  height?: number | null;
  onScreen?: boolean | null;
};

export function captureTargets(wire: readonly WireTarget[] | null | undefined): CaptureTarget[] {
  return (wire ?? []).map((target) => ({
    window: !!target.window,
    id: target.id ?? 0,
    title: target.title ?? "",
    application: target.application ?? "",
    width: target.width ?? 0,
    height: target.height ?? 0,
    onScreen: !!target.onScreen,
  }));
}

export function targetKey(target: Pick<CaptureTarget, "window" | "id">): string {
  return `${target.window ? "window" : "display"}:${target.id}`;
}

function settingId(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const id = Number(value);
  return Number.isInteger(id) && id >= 0 ? id : null;
}

export function currentSelection(values: Record<string, unknown>): CaptureSelection {
  return { display_id: settingId(values.display_id), window_id: settingId(values.window_id) };
}

function displays(targets: readonly CaptureTarget[]): CaptureTarget[] {
  return targets.filter((target) => !target.window);
}

/**
 * The settings that capture `target`. The first display is stored as "no display ID": that is what
 * the backend captures by default, and it keeps working when macOS renumbers the displays.
 */
export function selectionFor(target: CaptureTarget, targets: readonly CaptureTarget[]): CaptureSelection {
  if (target.window) return { display_id: null, window_id: target.id };
  return { display_id: displays(targets)[0]?.id === target.id ? null : target.id, window_id: null };
}

export function isSelected(
  target: CaptureTarget,
  selection: CaptureSelection,
  targets: readonly CaptureTarget[],
): boolean {
  if (selection.window_id !== null) return target.window && target.id === selection.window_id;
  if (target.window) return false;
  return selection.display_id === null ? displays(targets)[0]?.id === target.id : target.id === selection.display_id;
}

export function targetTitle(target: CaptureTarget, targets: readonly CaptureTarget[]): string {
  if (target.window) return target.title || `Window ${target.id}`;
  const all = displays(targets);
  return all.length > 1 ? `Display ${all.indexOf(target) + 1}` : "Entire screen";
}

export function targetDetail(target: CaptureTarget): string {
  const size = `${target.width}×${target.height}`;
  if (!target.window) return `${size} · ID ${target.id}`;
  return [target.application, size, target.onScreen ? "" : "not on screen"].filter(Boolean).join(" · ");
}

/** What the capture control shows for the saved settings; `targets` is undefined until listed. */
export function selectionLabel(selection: CaptureSelection, targets: readonly CaptureTarget[] | undefined): string {
  if (selection.window_id !== null) {
    const window = targets?.find((target) => target.window && target.id === selection.window_id);
    if (window) return `${window.application}: ${window.title}`;
    return targets ? `Window ${selection.window_id} (closed)` : `Window ${selection.window_id}`;
  }
  if (selection.display_id === null) return "Entire screen";
  const all = targets ? displays(targets) : [];
  const index = all.findIndex((target) => target.id === selection.display_id);
  if (index < 0) return `Display ID ${selection.display_id}${targets ? " (not connected)" : ""}`;
  return all.length > 1 ? `Display ${index + 1}` : "Entire screen";
}

export function filterTargets(targets: readonly CaptureTarget[], query: string): CaptureTarget[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [...targets];
  return targets.filter((target) => {
    const text = `${targetTitle(target, targets)} ${target.application} ${target.title}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** Whether a thumbnail reply holds the picture it claims to: `width * height` RGBA pixels. */
export function validThumbnail(width: number, height: number, bytes: number): boolean {
  return (
    Number.isInteger(width) && Number.isInteger(height) && width > 0 && height > 0 && bytes === width * height * 4
  );
}
