import { api, byId, element, showError, weekdays, write } from "./ui.js";
import { clockRange, parseTime, renderTimetable, timeLabel } from "./timetable.js";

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
  let dirty = false;
  let loading = false;
  let saving = false;
  let ignoreClick = false;

  try {
    const previous = localStorage.getItem(zoomPreference);
    if ([...zoom.options].some((option) => option.value === previous)) zoom.value = previous;
  } catch {
    // The default zoom still works when browser storage is blocked.
  }

  function updateControls() {
    const unavailable = !draft || loading || saving;
    byId("open-hours").disabled = unavailable;
    zoom.disabled = unavailable;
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
      conflict,
      dropBlock,
    }, Number(zoom.value));
    byId("builder-window").textContent = clockRange(draft.start, draft.end);
    updateControls();
  }

  function changeDraft() {
    dirty = true;
    showError("builder-error");
    render();
  }

  async function enter(discard = false) {
    if (loading || saving || (dirty && !discard)) return;
    loading = true;
    updateControls();
    showError("builder-error");
    try {
      draft = await api("/api/schedule");
      onSchedule(draft);
      // Work on a separate copy from the schedule Home displays.
      draft = structuredClone(draft);
      dirty = false;
      render();
    } catch (error) {
      showError("builder-error", error.message);
    } finally {
      loading = false;
      updateControls();
    }
  }

  function conflict(candidate, original) {
    if (candidate.start < draft.start || candidate.start + candidate.duration > draft.end) {
      return "This block falls outside " + clockRange(draft.start, draft.end) + ".";
    }
    const other = draft.blocks.find((block) => block !== original && block.day === candidate.day &&
      block.start < candidate.start + candidate.duration && candidate.start < block.start + block.duration);
    return other ? "This time overlaps with “" + other.title + "”." : "";
  }

  function dropBlock(candidate, original) {
    ignoreClick = true;
    setTimeout(() => { ignoreClick = false; }, 160);
    if (saving || loading) return;
    const message = conflict(candidate, original);
    if (message) {
      showError("builder-error", message);
      return;
    }
    if (candidate.start === original.start && candidate.day === original.day && candidate.duration === original.duration) return;
    draft.blocks[draft.blocks.indexOf(original)] = candidate;
    changeDraft();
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
    form.elements.color.value = values.color ?? "lime";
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
    const message = conflict(candidate, activeBlock);
    if (message) {
      showError("block-error", message);
      return;
    }
    if (activeBlock) draft.blocks[draft.blocks.indexOf(activeBlock)] = candidate;
    else draft.blocks.push(candidate);
    dialog.close();
    changeDraft();
  }

  async function saveSchedule() {
    if (!dirty || saving || loading) return;
    saving = true;
    updateControls();
    showError("builder-error");
    try {
      const published = await write("/api/schedule", "PUT", draft);
      draft = structuredClone(published);
      dirty = false;
      onSchedule(published);
      render();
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

  byId("save-schedule").addEventListener("click", saveSchedule);
  byId("discard-schedule").addEventListener("click", () => enter(true));
  zoom.addEventListener("change", () => {
    const widthBefore = timetable.querySelector(".timeline-track").clientWidth;
    const anchor = widthBefore ? timetable.scrollLeft / widthBefore : 0;
    render();
    timetable.scrollLeft = anchor * timetable.querySelector(".timeline-track").clientWidth;
    try {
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
    draft.blocks.splice(draft.blocks.indexOf(activeBlock), 1);
    dialog.close();
    changeDraft();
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
    draft.start = start;
    draft.end = end;
    changeDraft();
  });

  window.addEventListener("beforeunload", (event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  return { enter };
}
