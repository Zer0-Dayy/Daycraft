const byId = (id) => document.getElementById(id);
const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const fullWeekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const dateFormat = new Intl.DateTimeFormat(undefined, {
  month: "long", day: "numeric", year: "numeric", timeZone: "UTC",
});
const fullDateFormat = new Intl.DateTimeFormat(undefined, {
  weekday: "long", month: "long", day: "numeric", year: "numeric", timeZone: "UTC",
});
const monthFormat = new Intl.DateTimeFormat(undefined, { month: "short", timeZone: "UTC" });
const weekdayFormat = new Intl.DateTimeFormat(undefined, { weekday: "long", timeZone: "UTC" });
const svgNamespace = "http://www.w3.org/2000/svg";

let dashboard;
let dashboardRequest;
let libraryRequest;
let selectedDate = null;
let view = "schedule";
let editingItem;
let busy = false;
let savingEditor = false;
let heatmapKey;
let heatmapCursor;
let noticeTimeout;

function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

function icon(name) {
  const svg = document.createElementNS(svgNamespace, "svg");
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svgNamespace, "use");
  use.setAttribute("href", "#" + name);
  svg.append(use);
  return svg;
}

function iconButton(name, label, action) {
  const button = element("button", "icon-button", icon(name));
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.addEventListener("click", action);
  return button;
}

function utcDate(iso) {
  return new Date(iso + "T12:00:00Z");
}

function shiftDate(iso, offset) {
  const date = utcDate(iso);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

function mondayIndex(iso) {
  return (utcDate(iso).getUTCDay() + 6) % 7;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Daycraft could not complete that request.");
  return data;
}

function write(path, method, body) {
  return api(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function notify(message, error = false) {
  const notice = byId("notice");
  clearTimeout(noticeTimeout);
  notice.dataset.error = String(error);
  notice.textContent = message;
  notice.hidden = !message;
  if (message && !error) noticeTimeout = setTimeout(() => notify(""), 4500);
}

function selectDate(date) {
  selectedDate = date === dashboard?.today ? null : date;
  if (location.hash === "#activity") location.hash = "schedule";
  loadDashboard();
}

async function loadDashboard() {
  dashboardRequest?.abort();
  const controller = new AbortController();
  dashboardRequest = controller;
  const query = selectedDate ? "?date=" + encodeURIComponent(selectedDate) : "";
  try {
    const next = await api("/api/dashboard" + query, { signal: controller.signal });
    if (controller.signal.aborted) return;
    const changed = JSON.stringify(dashboard) !== JSON.stringify(next);
    dashboard = next;
    if (changed) renderDashboard();
  } catch (error) {
    if (!controller.signal.aborted) notify(error.message || "Could not load Daycraft.", true);
  }
}

function renderDashboard() {
  const { date, today, timezone, items } = dashboard;
  const isToday = date === today;
  const title = isToday ? "Today" : weekdayFormat.format(utcDate(date));
  byId("day-title").textContent = title;
  byId("day-date").textContent = dateFormat.format(utcDate(date));
  byId("today-button").disabled = isToday;
  byId("timezone").textContent = timezone;
  renderWeek(date, today);
  renderChecklist(items, date);
  renderProgress(items);
  renderHeatmap();
}

function renderWeek(selected, today) {
  const start = shiftDate(selected, -mondayIndex(selected));
  const oldFocus = document.activeElement?.dataset.weekDate;
  const days = weekdays.map((name, index) => {
    const date = shiftDate(start, index);
    const label = fullDateFormat.format(utcDate(date));
    const button = element("button", "day-button",
      element("span", "", name),
      element("strong", "", String(utcDate(date).getUTCDate())),
    );
    button.type = "button";
    button.dataset.weekDate = date;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(date === selected));
    if (date === today) button.setAttribute("aria-current", "date");
    button.addEventListener("click", () => selectDate(date));
    return button;
  });
  byId("week-days").replaceChildren(...days);
  if (oldFocus) days.find((button) => button.dataset.weekDate === oldFocus)?.focus();
}

function itemMeta(item) {
  const kind = item.kind === "habit" ? "Habit" : "Task";
  let schedule = "Every day";
  if (item.frequency === "weekly") schedule = item.weekdays.map((day) => weekdays[day]).join(", ");
  if (item.frequency === "once") schedule = dateFormat.format(utcDate(item.scheduled_date));
  return kind + " · " + schedule;
}

function emptyState(symbol, title, detail) {
  const add = element("button", "button secondary", icon("plus"), "Add an item");
  add.type = "button";
  add.addEventListener("click", () => openEditor());
  return element("div", "empty",
    element("span", "empty-icon", icon(symbol)),
    element("h3", "", title),
    element("p", "muted", detail),
    add,
  );
}

function completionInput(item, date, step = null) {
  const box = element("input");
  box.type = "checkbox";
  box.id = "completion-" + item.id + (step === null ? "" : "-" + step);
  box.checked = step === null ? item.completed : item.steps_checked.includes(step);
  box.disabled = date > dashboard.today;
  if (step === null) box.indeterminate = !item.completed && item.steps_checked.length > 0;
  box.addEventListener("change", () => updateCompletion(box, item, date, step));
  return box;
}

function renderChecklist(items, date) {
  const checklist = byId("checklist");
  const focused = document.activeElement?.id;
  byId("checklist-count").textContent = items.length
    ? items.length + (items.length === 1 ? " item" : " items") : "";
  if (!items.length) {
    checklist.replaceChildren(emptyState("calendar", "Nothing scheduled",
      "Add a task or habit to build your checklist."));
    return;
  }
  const list = element("div", "task-list");
  for (const item of items) {
    const label = element("label", "task-title",
      completionInput(item, date),
      element("span", "", element("strong", "", item.title), element("span", "task-meta", itemMeta(item))),
    );
    const header = element("div", "task-header", label);
    if (date >= dashboard.today) {
      header.append(iconButton("pencil", "Edit " + item.title, () => editFromChecklist(item.id)));
    }
    const card = element("article", "task", header);
    if (item.steps.length) {
      card.append(element("div", "steps", ...item.steps.map((name, step) =>
        element("label", "step-label", completionInput(item, date, step), element("span", "", name)))));
    }
    list.append(card);
  }
  checklist.replaceChildren(list);
  if (focused?.startsWith("completion-")) byId(focused)?.focus({ preventScroll: true });
}

async function updateCompletion(box, item, date, step) {
  const completed = box.checked;
  const before = step === null ? item.completed : item.steps_checked.includes(step);
  if (busy) {
    box.checked = before;
    if (step === null) box.indeterminate = !item.completed && item.steps_checked.length > 0;
    return;
  }
  busy = true;
  const focusId = box.id;
  const buttonWasFocused = document.activeElement === box;
  box.disabled = true;
  try {
    const body = { completed, revision: item.revision };
    if (step !== null) body.step = step;
    await write("/api/days/" + date + "/items/" + item.id, "PUT", body);
    notify("");
  } catch (error) {
    box.checked = before;
    if (step === null) box.indeterminate = !item.completed && item.steps_checked.length > 0;
    notify(error.message, true);
  } finally {
    await loadDashboard();
    busy = false;
    if (box.isConnected) box.disabled = date > dashboard.today;
    if (buttonWasFocused && document.activeElement === document.body) {
      byId(focusId)?.focus({ preventScroll: true });
    }
  }
}

function renderProgress(items) {
  const completed = items.filter((item) => item.completed).length;
  const percent = items.length ? Math.round(completed / items.length * 100) : 0;
  byId("progress-percent").textContent = percent + "%";
  byId("progress-text").textContent = completed + " of " + items.length + " complete";
  byId("ring-value").setAttribute("stroke-dasharray", percent + " 100");
}

function activityLevel(count) {
  if (count >= 8) return 4;
  if (count >= 5) return 3;
  if (count >= 3) return 2;
  return count > 0 ? 1 : 0;
}

function completionCount(count) {
  return count + (count === 1 ? " completed item" : " completed items");
}

function updateHeatmapDetail(day) {
  const count = dashboard.activity[day] || 0;
  byId("heatmap-detail").textContent = fullDateFormat.format(utcDate(day)) + " · " + completionCount(count);
}

function renderHeatmap() {
  const { today, date, activity } = dashboard;
  const grid = byId("heatmap-grid");
  const nextKey = today + JSON.stringify(activity);
  const total = Object.values(activity).reduce((sum, count) => sum + count, 0);
  byId("activity-total").textContent = completionCount(total);
  if (nextKey !== heatmapKey) {
    const focused = document.activeElement?.dataset.activityDate;
    const first = shiftDate(today, -364);
    const start = shiftDate(first, -mondayIndex(first));
    const months = [];
    const cells = [];
    const rangeLength = 365 + mondayIndex(first);
    const columns = Math.ceil(rangeLength / 7);
    if (!heatmapCursor || heatmapCursor < first) heatmapCursor = today;
    let previousMonth;
    for (let column = 0; column < columns; column++) {
      const weekStart = shiftDate(start, column * 7);
      const labelDate = column === 0 ? first : weekStart;
      const month = labelDate.slice(0, 7);
      const hasRoom = column > 0 || shiftDate(weekStart, 14).startsWith(month);
      const label = month !== previousMonth && hasRoom ? monthFormat.format(utcDate(labelDate)) : "";
      previousMonth = month;
      months.push(element("span", "", label));
      for (let row = 0; row < 7; row++) {
        const day = shiftDate(weekStart, row);
        if (day < first || day > today) {
          cells.push(element("span"));
          continue;
        }
        const count = activity[day] || 0;
        const button = element("button");
        button.type = "button";
        button.dataset.activityDate = day;
        button.dataset.level = String(activityLevel(count));
        button.title = fullDateFormat.format(utcDate(day)) + " · " + completionCount(count);
        button.setAttribute("aria-label", button.title);
        button.tabIndex = day === heatmapCursor ? 0 : -1;
        button.addEventListener("focus", () => {
          grid.querySelector('[tabindex="0"]')?.setAttribute("tabindex", "-1");
          button.tabIndex = 0;
          heatmapCursor = day;
          updateHeatmapDetail(day);
        });
        button.addEventListener("click", () => {
          updateHeatmapDetail(day);
          selectDate(day);
          if (view === "activity") requestAnimationFrame(() => byId("checklist-title").focus());
        });
        cells.push(button);
      }
    }
    byId("heatmap-months").replaceChildren(...months);
    grid.replaceChildren(...cells);
    if (focused) grid.querySelector('[data-activity-date="' + focused + '"]')?.focus({ preventScroll: true });
    if (!heatmapKey) scrollActivityToRecent();
    heatmapKey = nextKey;
  }
  for (const button of grid.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.activityDate === date));
  }
  const detailDay = date <= today && date >= shiftDate(today, -364) ? date : today;
  updateHeatmapDetail(detailDay);
}

function scrollActivityToRecent() {
  const scroller = byId("heatmap-scroll");
  scroller.scrollLeft = scroller.scrollWidth;
}

async function loadLibrary() {
  libraryRequest?.abort();
  const controller = new AbortController();
  libraryRequest = controller;
  try {
    const data = await api("/api/items", { signal: controller.signal });
    if (!controller.signal.aborted) renderLibrary(data.items);
  } catch (error) {
    if (!controller.signal.aborted) notify(error.message, true);
  }
}

function renderLibrary(items) {
  const library = byId("library");
  if (!items.length) {
    library.replaceChildren(emptyState("list", "No items yet", "Create your first task or habit."));
    return;
  }
  const list = element("div", "library-list");
  for (const item of items) {
    const text = element("div", "library-text",
      element("strong", "", item.title),
      element("span", "task-meta", itemMeta(item)),
    );
    const actions = element("div", "library-actions",
      iconButton("pencil", "Edit " + item.title, () => openEditor(item)),
      iconButton("archive", "Archive " + item.title, () => archive(item)),
    );
    list.append(element("div", "library-row", text, actions));
  }
  library.replaceChildren(list);
}

async function editFromChecklist(id) {
  try {
    const data = await api("/api/items");
    const item = data.items.find((entry) => entry.id === id);
    if (item) openEditor(item);
    else notify("This occurrence belongs to an archived item.");
  } catch (error) {
    notify(error.message, true);
  }
}

async function archive(item) {
  if (!window.confirm("Archive “" + item.title + "”? It will stop appearing on upcoming days.")) return;
  try {
    await write("/api/items/" + item.id + "/archive", "POST", { revision: item.revision });
    notify("Item archived.");
  } catch (error) {
    notify(error.message, true);
  } finally {
    await Promise.all([loadLibrary(), loadDashboard()]);
  }
}

function updateEditorFrequency() {
  const value = byId("frequency").value;
  byId("date-field").hidden = value !== "once";
  byId("scheduled-date").required = value === "once";
  byId("weekday-field").hidden = value !== "weekly";
}

function addStep(name = "", focus = false) {
  const field = byId("step-fields");
  if (field.children.length >= 30) return;
  const input = element("input");
  input.maxLength = 120;
  input.placeholder = "Subtask name";
  input.setAttribute("aria-label", "Subtask name");
  input.value = name;
  const remove = iconButton("close", "Remove subtask", () => {
    row.remove();
    byId("add-step").disabled = false;
    (field.querySelector("input") || byId("add-step")).focus();
  });
  const row = element("div", "step-field", input, remove);
  field.append(row);
  byId("add-step").disabled = field.children.length >= 30;
  if (focus) input.focus();
}

function openEditor(item = null) {
  const dialog = byId("editor");
  if (dialog.open) return;
  if (!dashboard) {
    notify("Daycraft is loading. Try again in a moment.");
    return;
  }
  editingItem = item;
  const form = byId("item-form");
  form.reset();
  byId("editor-title").textContent = item ? "Edit item" : "New item";
  byId("item-name").value = item?.title || "";
  form.elements.kind.value = item?.kind || "task";
  byId("frequency").value = item?.frequency || "once";
  const date = byId("scheduled-date");
  const defaultDate = dashboard.date > dashboard.today ? dashboard.date : dashboard.today;
  date.value = item?.scheduled_date || defaultDate;
  date.min = item?.scheduled_date && item.scheduled_date < dashboard.today ? item.scheduled_date : dashboard.today;
  for (const option of byId("weekday-options").querySelectorAll("input")) {
    option.checked = item?.weekdays.includes(Number(option.value)) || false;
  }
  byId("step-fields").replaceChildren();
  byId("add-step").disabled = false;
  for (const name of item?.steps || []) addStep(name);
  byId("editor-error").hidden = true;
  updateEditorFrequency();
  dialog.showModal();
}

async function saveItem(event) {
  event.preventDefault();
  if (savingEditor) return;
  const form = event.currentTarget;
  const frequency = form.elements.frequency.value;
  const body = {
    title: form.elements.title.value.trim(),
    kind: form.elements.kind.value,
    frequency,
    scheduled_date: form.elements.scheduled_date.value,
    weekdays: [...byId("weekday-options").querySelectorAll("input:checked")].map((input) => Number(input.value)),
    steps: [...byId("step-fields").querySelectorAll("input")].map((input) => input.value.trim()).filter(Boolean),
  };
  const errorField = byId("editor-error");
  if (frequency === "weekly" && !body.weekdays.length) {
    errorField.textContent = "Select at least one weekday.";
    errorField.hidden = false;
    byId("weekday-options").querySelector("input").focus();
    return;
  }
  const item = editingItem;
  savingEditor = true;
  byId("save-item").disabled = true;
  errorField.hidden = true;
  if (item) body.revision = item.revision;
  try {
    await write(item ? "/api/items/" + item.id : "/api/items", item ? "PUT" : "POST", body);
    byId("editor").close();
    notify(item ? "Item updated." : "Item added.");
    if (!item && frequency === "once" && view === "schedule") {
      selectDate(body.scheduled_date);
    } else {
      await loadDashboard();
    }
    if (view === "items") await loadLibrary();
  } catch (error) {
    errorField.textContent = error.message;
    errorField.hidden = false;
  } finally {
    savingEditor = false;
    byId("save-item").disabled = false;
  }
}

function syncView() {
  const hash = location.hash.slice(1);
  view = hash === "items" || hash === "activity" ? hash : "schedule";
  byId("schedule-view").hidden = view !== "schedule";
  byId("items-view").hidden = view !== "items";
  byId("activity-view").hidden = view === "items";
  byId("view-name").textContent = { schedule: "Schedule", items: "All items", activity: "Activity" }[view];
  for (const link of document.querySelectorAll("[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (view === "items") loadLibrary();
  if (view === "activity") scrollActivityToRecent();
}

for (const [index, name] of weekdays.entries()) {
  const option = element("input");
  option.type = "checkbox";
  option.value = String(index);
  option.setAttribute("aria-label", fullWeekdays[index]);
  byId("weekday-options").append(element("label", "", option, element("span", "", name)));
}

byId("heatmap-grid").addEventListener("keydown", (event) => {
  const offset = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7 }[event.key];
  const from = event.target.dataset.activityDate;
  if (!offset || !from) return;
  event.preventDefault();
  const next = shiftDate(from, offset);
  byId("heatmap-grid").querySelector('[data-activity-date="' + next + '"]')?.focus();
});
byId("checklist-title").tabIndex = -1;
byId("new-item").addEventListener("click", () => openEditor());
byId("today-button").addEventListener("click", () => selectDate(null));
byId("prev-week").addEventListener("click", () => dashboard && selectDate(shiftDate(dashboard.date, -7)));
byId("next-week").addEventListener("click", () => dashboard && selectDate(shiftDate(dashboard.date, 7)));
byId("frequency").addEventListener("change", updateEditorFrequency);
byId("add-step").addEventListener("click", () => addStep("", true));
byId("item-form").addEventListener("submit", saveItem);
for (const id of ["close-editor", "cancel-editor"]) {
  byId(id).addEventListener("click", () => !savingEditor && byId("editor").close());
}
byId("editor").addEventListener("cancel", (event) => {
  if (savingEditor) event.preventDefault();
});
window.addEventListener("hashchange", syncView);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !busy && !savingEditor) {
    loadDashboard();
    if (view === "items") loadLibrary();
  }
});
setInterval(() => {
  if (!document.hidden && !busy && !savingEditor) loadDashboard();
}, 30000);
syncView();
loadDashboard();
