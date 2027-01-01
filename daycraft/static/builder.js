import { api, byId, element, showError, weekdays, write } from "./ui.js";
import { setupPalette } from "./colors.js";
import { downloadPdf } from "./pdf.js";
import { place } from "./planner.js";
import { blockRange, clockRange, parseTime, renderTimetable, timeLabel } from "./timetable.js";

const zoomPreference = "daycraft-builder-zoom";

export function setupBuilder(onSchedule, notify) {
  const timetable = byId("builder-timetable");
  const zoom = byId("builder-zoom");
  const form = byId("block-form");
  const dialog = byId("block-editor");
  const hoursDialog = byId("hours-editor");
  const days = weekdays.map((_, weekday) => ({ weekday }));
  let draft;
  let clipboard;
  let activeBlock;
  const past = [];
  const future = [];
  let saved;
  let dirty = false;
  const renderPalette = setupPalette(form, (palette) => changeDraft({ palette }));
  let loading = false;
  let saving = false;
  let ignoreClick = false;

  try {
    const previous = document.documentElement.dataset.zoom || localStorage.getItem(zoomPreference);
    if ([...zoom.options].some((option) => option.value === previous)) zoom.value = previous;
  } catch {
    // The default zoom still works when browser storage is blocked.
  }

  function updateControls() {
    const unavailable = !draft || loading || saving;
    byId("open-hours").disabled = unavailable;
    zoom.disabled = unavailable;
    byId("builder-pdf").disabled = unavailable;
    byId("undo").disabled = unavailable || !past.length;
    byId("redo").disabled = unavailable || !future.length;
    byId("add-block").disabled = unavailable;
    byId("paste-block").disabled = unavailable || !clipboard;
    byId("save-schedule").disabled = unavailable || !dirty;
    byId("discard-schedule").disabled = unavailable;
    byId("discard-schedule").hidden = !dirty;
    byId("draft-status").textContent = dirty ? "Unsaved changes" : "";
  }

  function render() {
    renderTimetable(timetable, draft, days, {
      openBlock: (block) => openBlock(block, block),
      addBlock: (day, start) => openBlock(undefined, { day, start }),
      dropBlock,
    }, Number(zoom.value));
    byId("builder-window").textContent = clockRange(draft.start, draft.end);
    updateControls();
  }

  function changeDraft(fields) {
    past.push(draft);
    if (past.length > 50) past.shift();
    future.length = 0;
    draft = { ...draft, ...fields };
    dirty = true;
    showError("builder-error");
    render();
  }

  function restore(from, to) {
    if (loading || saving || !from.length) return;
    to.push(draft);
    draft = from.pop();
    dirty = draft !== saved;
    showError("builder-error");
    render();
  }

  function reset(schedule) {
    draft = saved = schedule;
    dirty = false;
    past.length = future.length = 0;
    onSchedule(schedule);
    render();
  }

  async function enter(discard = false) {
    if (loading || saving || (dirty && !discard)) return;
    loading = true;
    updateControls();
    showError("builder-error");
    try {
      reset(await api("/api/schedule"));
    } catch (error) {
      showError("builder-error", error.message);
    } finally {
      loading = false;
      updateControls();
    }
  }

  function insert(candidate, original) {
    const { blocks, removed } = place(draft.blocks, candidate, original);
    if (removed.length) {
      const names = removed.map((block) => block.title + " · " + blockRange(block)).join("\n");
      if (!window.confirm("Replace these fully covered blocks?\n\n" + names)) return false;
    }
    changeDraft({ blocks });
    return true;
  }

  function dropBlock(candidate, source, copy) {
    ignoreClick = true;
    setTimeout(() => { ignoreClick = false; }, 160);
    if (saving || loading || !draft.blocks.includes(source)) return;
    if (candidate.start === source.start && candidate.day === source.day && candidate.duration === source.duration) return;
    insert(candidate, copy ? undefined : source);
  }

  function openBlock(original, values = {}) {
    if (!draft || saving || loading) return;
    activeBlock = original;
    const start = values.start ?? draft.start;
    byId("block-editor-title").textContent = original ? "Edit block" : "New block";
    form.elements.title.value = values.title ?? "";
    form.elements.day.value = String(values.day ?? 0);
    form.elements.start.value = timeLabel(start);
    form.elements.duration.value = values.duration ?? Math.min(60, draft.end - start);
    renderPalette(draft.palette, values.color ?? "lime");
    byId("block-actions").hidden = !original;
    showError("block-error");
    if (!dialog.open) dialog.showModal();
  }

  function applyBlock(event) {
    event.preventDefault();
    const candidate = {
      title: form.elements.title.value.trim(),
      day: Number(form.elements.day.value),
      start: parseTime(form.elements.start.value),
      duration: form.elements.duration.valueAsNumber,
      color: form.elements.color.value,
    };
    if (!candidate.title) {
      showError("block-error", "Give the block a name.");
      return;
    }
    if (!Number.isFinite(candidate.start) || candidate.start === 1440) {
      showError("block-error", "Enter a start time in 24-hour format, such as 06:30.");
      return;
    }
    if (candidate.start < draft.start || candidate.start + candidate.duration > draft.end) {
      showError("block-error", "This block falls outside " + clockRange(draft.start, draft.end) + ".");
      return;
    }
    if (insert(candidate, activeBlock)) dialog.close();
  }

  async function saveSchedule() {
    if (!dirty || saving || loading) return;
    saving = true;
    updateControls();
    showError("builder-error");
    try {
      const published = await write("/api/schedule", "PUT", draft);
      reset(published);
      notify("Schedule saved.");
    } catch (error) {
      showError("builder-error", error.message);
    } finally {
      saving = false;
      updateControls();
    }
  }

  weekdays.forEach((name, index) => {
    const option = element("option", "", name);
    option.value = String(index);
    form.elements.day.append(option);
  });

  timetable.addEventListener("click", (event) => {
    if (ignoreClick && event.detail > 0) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  byId("builder-pdf").addEventListener("click", () => downloadPdf(draft, notify));
  byId("undo").addEventListener("click", () => restore(past, future));
  byId("redo").addEventListener("click", () => restore(future, past));
  window.addEventListener("keydown", (event) => {
    if (byId("builder-view").hidden || document.querySelector("dialog[open]") ||
        !(event.ctrlKey || event.metaKey) || event.altKey) return;
    const key = event.key.toLowerCase();
    if (key !== "z" && key !== "y") return;
    event.preventDefault();
    if (key === "y" || event.shiftKey) restore(future, past);
    else restore(past, future);
  });
  byId("save-schedule").addEventListener("click", saveSchedule);
  byId("discard-schedule").addEventListener("click", () => enter(true));
  zoom.addEventListener("change", () => {
    const widthBefore = timetable.querySelector(".timeline-track").clientWidth;
    const anchor = widthBefore ? timetable.scrollLeft / widthBefore : 0;
    render();
    timetable.scrollLeft = anchor * timetable.querySelector(".timeline-track").clientWidth;
    try {
      write("/api/preferences","PUT",{zoom:zoom.value}).catch(e=>notify(e.message,true));
      localStorage.setItem(zoomPreference, zoom.value);
    } catch {
      // The zoom still applies for the current page.
    }
  });
  byId("add-block").addEventListener("click", () => openBlock());
  byId("paste-block").addEventListener("click", () => openBlock(undefined, {
    ...clipboard,
    start: Math.min(clipboard.start + clipboard.duration, draft.end - 1),
  }));
  byId("copy-block").addEventListener("click", () => {
    clipboard = { ...activeBlock };
    dialog.close();
    updateControls();
    notify("Block copied.");
  });
  byId("duplicate-block").addEventListener("click", () => {
    openBlock(undefined, { ...activeBlock, start: activeBlock.start + activeBlock.duration });
    form.elements.start.focus();
  });
  byId("delete-block").addEventListener("click", () => {
    changeDraft({ blocks: draft.blocks.filter((block) => block !== activeBlock) });
    dialog.close();
  });
  form.addEventListener("submit", applyBlock);

  byId("open-hours").addEventListener("click", () => {
    byId("hours-start").value = timeLabel(draft.start);
    byId("hours-end").value = timeLabel(draft.end);
    showError("hours-error");
    hoursDialog.showModal();
  });
  byId("hours-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const start = parseTime(byId("hours-start").value);
    const end = parseTime(byId("hours-end").value);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) {
      showError("hours-error", "Enter a start and end in 24-hour format, with the end after the start.");
      return;
    }
    const outside = draft.blocks.find((block) => block.start < start || block.start + block.duration > end);
    if (outside) {
      showError("hours-error", "Move or resize “" + outside.title + "” before applying these hours.");
      return;
    }
    hoursDialog.close();
    if (start === draft.start && end === draft.end) return;
    changeDraft({ start, end });
  });

  window.addEventListener("beforeunload", (event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  return { enter };
}
