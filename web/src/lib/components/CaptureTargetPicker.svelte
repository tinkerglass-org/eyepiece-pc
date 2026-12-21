<script lang="ts">
  /**
   * The macOS capture target: a button naming what is captured, and a dialog with a preview of
   * every display and window to choose another. Previews are fetched one at a time while it is open.
   */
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
    type CaptureSelection,
    type CaptureTarget,
  } from "../capture-targets";
  import type { RpcCommand, RpcResponse } from "../rpc";

  let {
    values,
    workerConnected,
    request,
    choose,
  }: {
    values: Record<string, unknown>;
    workerConnected: boolean;
    request: (command: RpcCommand) => Promise<RpcResponse>;
    choose: (selection: CaptureSelection) => Promise<boolean>;
  } = $props();

  type Picture = ImageData | "failed";

  const uid = $props.id();
  const titleId = `${uid}-title`;
  let dialog: HTMLDialogElement | undefined = $state();
  let open = $state(false);
  let targets = $state.raw<CaptureTarget[]>();
  let pictures = $state.raw<Record<string, Picture>>({});
  let loading = $state(false);
  let failure = $state("");
  let query = $state("");
  // a newer listing or a closed dialog abandons the previews still being fetched
  let generation = 0;
  let named = false;

  const selection = $derived(currentSelection(values));
  const label = $derived(selectionLabel(selection, targets));
  const shown = $derived(filterTargets(targets ?? [], query));
  const sections = $derived(
    [
      { name: "Screens", items: shown.filter((target) => !target.window) },
      { name: "Windows", items: shown.filter((target) => target.window) },
    ].filter((section) => section.items.length),
  );

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  });

  // a saved window is only a number until the windows are listed: fetch their names once
  $effect(() => {
    if (named || !workerConnected || selection.window_id === null) return;
    named = true;
    void list(false);
  });

  function message(error: unknown): string {
    return error instanceof Error ? error.message : String(error);
  }

  async function list(withPictures: boolean) {
    const current = ++generation;
    loading = true;
    failure = "";
    try {
      const response = await request({ listCaptureTargets: {} });
      if (current !== generation) return;
      targets = captureTargets(response.captureTargets?.targets);
      named = true;
    } catch (error) {
      if (current === generation) failure = message(error);
      return;
    } finally {
      if (current === generation) loading = false;
    }
    if (withPictures) await loadPictures(current, targets);
  }

  async function loadPictures(current: number, list: readonly CaptureTarget[]) {
    for (const target of list) {
      if (current !== generation || !open) return;
      const key = targetKey(target);
      let picture: Picture = "failed";
      try {
        const reply = (await request({ getCaptureThumbnail: { window: target.window, id: target.id } }))
          .captureThumbnail;
        const width = reply?.width ?? 0;
        const height = reply?.height ?? 0;
        const rgba = reply?.rgba;
        if (rgba && validThumbnail(width, height, rgba.byteLength)) {
          picture = new ImageData(new Uint8ClampedArray(rgba), width, height);
        }
      } catch {
        // no preview (macOS 13, a window that closed meanwhile): the tile keeps its placeholder
      }
      if (current !== generation) return;
      pictures = { ...pictures, [key]: picture };
    }
  }

  function show() {
    open = true;
    query = "";
    pictures = {};
    void list(true);
  }

  function closed() {
    open = false;
    generation++;
    loading = false;
  }

  async function pick(target: CaptureTarget) {
    if (!targets) return;
    if (await choose(selectionFor(target, targets))) open = false;
  }

  function paint(canvas: HTMLCanvasElement, picture: ImageData) {
    const draw = (image: ImageData) => {
      canvas.width = image.width;
      canvas.height = image.height;
      canvas.getContext("2d")?.putImageData(image, 0, 0);
    };
    draw(picture);
    return { update: draw };
  }
</script>

<div class="target-picker">
  <span class="current" title={label}>{label}</span>
  <button class="secondary" disabled={!workerConnected} onclick={show}>Choose…</button>
</div>

<dialog bind:this={dialog} aria-labelledby={titleId} onclose={closed}>
  <header>
    <h2 id={titleId}>Choose What to Capture</h2>
    <input type="search" aria-label="Filter windows" placeholder="Filter by app or title" bind:value={query} />
    <button class="secondary" disabled={loading} onclick={() => ((pictures = {}), void list(true))}
      >{loading ? "Listing…" : "Refresh"}</button
    >
    <button class="secondary" onclick={() => (open = false)}>Close</button>
  </header>
  {#if failure}<p class="failure" role="alert">{failure}</p>{/if}
  <div class="targets">
    {#each sections as section (section.name)}
      <h3>{section.name}</h3>
      <ul>
        {#each section.items as target (targetKey(target))}
          {@const picture = pictures[targetKey(target)]}
          {@const title = targetTitle(target, targets ?? [])}
          <li>
            <button
              class="tile"
              class:selected={isSelected(target, selection, targets ?? [])}
              aria-pressed={isSelected(target, selection, targets ?? [])}
              title={target.window ? `${target.application}: ${target.title}` : title}
              onclick={() => pick(target)}
            >
              <span class="picture" class:dim={!target.onScreen}>
                {#if picture instanceof ImageData}<canvas use:paint={picture}></canvas>
                {:else}<span class="placeholder">{picture === "failed" ? "No preview" : "Loading…"}</span>{/if}
              </span>
              <span class="name">{title}</span>
              <span class="detail">{targetDetail(target)}</span>
            </button>
          </li>
        {/each}
      </ul>
    {:else}
      {#if !failure}
        <p class="empty">
          {loading ? "Listing screens and windows…" : targets?.length ? "Nothing matches the filter." : "Nothing to capture."}
        </p>
      {/if}
    {/each}
  </div>
  <p class="hint">
    A window is captured by itself, also while other windows cover it. A window that is minimized sends no picture, and
    a window that is closed stops the stream.
  </p>
</dialog>

<style>
  .target-picker {
    display: flex;
    min-width: 0;
    gap: 6px;
  }
  .current {
    flex: 1;
    min-width: 0;
    height: 37px;
    padding: 9px 10px;
    overflow: hidden;
    border: 1px solid #384743;
    border-radius: 7px;
    background: #0f1615;
    color: #e4ebe7;
    font-size: 13px;
    font-weight: 400;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .target-picker button {
    padding: 8px;
    white-space: nowrap;
  }
  dialog {
    width: min(1040px, calc(100vw - 32px));
    max-height: calc(100vh - 32px);
    padding: 20px;
    border: 1px solid #3a4a45;
    border-radius: 14px;
    background: #151c1b;
    color: #e9efec;
  }
  dialog[open] {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  dialog::backdrop {
    background: #000000a0;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  h2 {
    flex: 1 1 200px;
    margin: 0;
    font-size: 17px;
  }
  header input {
    flex: 1 1 200px;
  }
  .targets {
    min-height: 120px;
    overflow-y: auto;
  }
  h3 {
    margin: 0 0 8px;
    color: #a9beb3;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  ul {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
    gap: 10px;
    margin: 0 0 18px;
    padding: 2px;
    list-style: none;
  }
  .tile {
    display: grid;
    gap: 4px;
    width: 100%;
    padding: 8px;
    border: 1px solid #303d39;
    border-radius: 10px;
    background: #111918;
    color: inherit;
    text-align: left;
  }
  .tile:hover {
    border-color: #66917d;
    background: #1a2523;
  }
  .tile.selected {
    border-color: #7fe0bf;
    box-shadow: 0 0 0 1px #7fe0bf;
  }
  .picture {
    display: grid;
    place-items: center;
    aspect-ratio: 16 / 10;
    overflow: hidden;
    border-radius: 6px;
    background: #0a0f0e;
  }
  .picture.dim canvas {
    opacity: 0.6;
  }
  canvas {
    max-width: 100%;
    max-height: 100%;
    min-width: 0;
    min-height: 0;
    object-fit: contain;
  }
  .placeholder {
    color: #7d8f86;
    font-size: 12px;
  }
  .name,
  .detail {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .name {
    font-size: 13px;
    font-weight: 600;
  }
  .detail {
    color: #91a39a;
    font-size: 11px;
  }
  .failure {
    margin: 0;
    color: #ffc2ad;
  }
  .empty,
  .hint {
    margin: 0;
    color: #91a39a;
    font-size: 12px;
  }
</style>
