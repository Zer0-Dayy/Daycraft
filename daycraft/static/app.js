import { setupWorkspace } from "./workspace.js";
import { setupBuilder } from "./builder.js";
import { flowStats, upcoming } from "./planner.js";
import { downloadPdf } from "./pdf.js";
import { blockRange, clockRange, currentWeek, renderTimetable, showBlockDetails } from "./timetable.js";
import { api, byId, element, iconButton, mondayIndex, shiftDate, shortDays, showError, utcDate, weekdays, write } from "./ui.js";

const fullDate = new Intl.DateTimeFormat(undefined, {
  weekday: "long", month: "long", day: "numeric", year: "numeric", timeZone: "UTC",
});
const dueDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const monthFormat = new Intl.DateTimeFormat(undefined, { month: "short", timeZone: "UTC" });

let dashboard;
let weeklyPlan;
let homeKey;
let dashboardRequest;
let libraryRequest;
let view;
let editingHabit;
let savingHabit = false;
let checking = false;
let noticeTimeout;
let heatmapKey;
let heatmapCursor;
let heatmapDate;
let keepHeatmapAtEnd = true;

function notify(message, error = false) {
  const notice = byId("notice");
  clearTimeout(noticeTimeout);
  notice.dataset.error = String(error);
  notice.classList.toggle("earned", message === "✦ Perfect Day");
  notice.textContent = message;
  notice.hidden = !message;
  if (message) noticeTimeout = setTimeout(() => notify(""), error ? 10000 : 4500);
}

function acceptSchedule(plan) {
  if (weeklyPlan && weeklyPlan.revision > plan.revision) return;
  weeklyPlan = plan;
  renderHomeSchedule();
}

const workspace = setupWorkspace({notify, loadDashboard, progressLabel});
let flow = "progress";
for (const button of document.querySelectorAll("[data-flow]")) {
  button.addEventListener("click", () => {
    flow = button.dataset.flow;
    for (const option of document.querySelectorAll("[data-flow]")) {
      option.setAttribute("aria-pressed", option === button);
    }
    if (dashboard) renderHeatmap();
  });
}
const builder = setupBuilder(acceptSchedule, notify);

async function loadSchedule() {
  try {
    acceptSchedule(await api("/api/schedule"));
  } catch (error) {
    notify(error.message, true);
  }
}

function renderHomeSchedule() {
  if (!weeklyPlan || !dashboard) return;
  const key = weeklyPlan.revision + ":" + dashboard.today;
  if (key === homeKey) return;
  homeKey = key;
  renderTimetable(byId("home-timetable"), weeklyPlan, currentWeek(dashboard.today), {
    openBlock: showBlockDetails,
  });
  byId("home-window").textContent = clockRange(weeklyPlan.start, weeklyPlan.end);
  byId("home-window").title = "Tracker timezone " + dashboard.timezone;
  byId("home-empty").hidden = weeklyPlan.blocks.length > 0;
  byId("home-pdf").disabled = false;
  renderLive();
}

byId("home-pdf").addEventListener("click", () => downloadPdf(weeklyPlan, notify));

function duration(minutes) {
  return [minutes >= 1440 && Math.floor(minutes / 1440) + "d",
    minutes % 1440 >= 60 && Math.floor(minutes % 1440 / 60) + "h",
    minutes % 60 && (minutes % 60) + " min"].filter(Boolean).join(" ");
}

function renderLive() {
  if (!dashboard || !weeklyPlan) return;
  const { blocks, start, end } = weeklyPlan;
  byId("live-strip").hidden = !blocks.length;
  if (!blocks.length) return;
  const clock = new Intl.DateTimeFormat("en-GB", {
    timeZone: dashboard.timezone, hourCycle: "h23", hour: "2-digit", minute: "2-digit",
  });
  const [hour, minute] = clock.format(new Date()).split(":").map(Number);
  const now = hour * 60 + minute;
  const day = mondayIndex(dashboard.today);
  const { current, next, wait } = upcoming(blocks, day, now);
  byId("now-title").textContent = current?.title ?? "Free time";
  byId("now-time").textContent = current
    ? blockRange(current) + " · " + duration(current.start + current.duration - now) + " left"
    : duration(wait) + " available";
  byId("next-title").textContent = next.title;
  const label = day === next.day ? "Next " : "";
  byId("next-time").textContent = (wait + now >= 1440 ? label + weekdays[next.day] + " · " : "") + blockRange(next);
  const track = byId("home-timetable").querySelector('[data-today] .timeline-track');
  track.querySelector(".now-line")?.remove();
  if (now >= start && now < end) {
    const line = element("span", "now-line");
    line.style.left = (now - start) * 100 / (end - start) + "%";
    track.append(line);
  }
}

async function loadDashboard() {
  dashboardRequest?.abort();
  const controller = new AbortController();
  dashboardRequest = controller;
  try {
    const next = await api("/api/dashboard", { signal: controller.signal });
    if (controller.signal.aborted || JSON.stringify(next) === JSON.stringify(dashboard)) return;
    if (!heatmapDate || heatmapDate === dashboard?.today) heatmapDate = next.today;
    const previous = dashboard?.today === next.today && dashboard.progress[next.today];
    const current = next.progress[next.today];
    dashboard = next;
    workspace.renderToday(next);
    byId("home-date").textContent = fullDate.format(utcDate(dashboard.today));
    renderHomeSchedule();
    renderChecklist();
    renderHeatmap();
    if (previous && current && current.done > previous.done && current.done === current.total && previous.done < previous.total) {
      byId("heatmap-grid").querySelector('[data-activity-date="' + next.today + '"]')?.classList.add("celebrate");
      notify("✦ Perfect Day");
    }
  } catch (error) {
    if (!controller.signal.aborted) notify(error.message, true);
  }
}

function renderChecklist() {
  const habits = dashboard.items;
  byId("habit-count").textContent = habits.length ? progressLabel(dashboard.habit_progress[dashboard.today]) : "";
  const checklist = byId("checklist");
  const focus = document.activeElement?.id;
  if (!habits.length) {
    checklist.replaceChildren(element("p", "empty", "No habits due today."));
    return;
  }
  const rows = element("div", "checklist-items");
  for (const habit of habits) {
    const main = element("label", "habit-label",
      completionInput(habit), element("strong", "", habit.title),
    );
    const row = element("article", "habit-row", main);
    if (habit.steps.length) {
      row.append(element("div", "checklist-steps", ...habit.steps.map((name, index) => (
        element("label", "step-label", completionInput(habit, index), element("span", "", name))
      ))));
    }
    rows.append(row);
  }
  checklist.replaceChildren(rows);
  if (focus?.startsWith("complete-")) byId(focus)?.focus({ preventScroll: true });
}

function completionInput(habit, step = null) {
  const checkbox = element("input", step === null ? "habit-checkbox" : "");
  checkbox.type = "checkbox";
  checkbox.id = "complete-" + habit.id + (step === null ? "" : "-" + step);
  syncCheckbox(checkbox, habit, step);
  checkbox.disabled = checking;
  const day = dashboard.today;
  checkbox.addEventListener("change", () => toggleHabit(checkbox, habit, day, step));
  return checkbox;
}

function syncCheckbox(box, habit, step) {
  box.checked = step === null ? habit.completed : habit.steps_checked.includes(step);
  if (step === null) box.indeterminate = !habit.completed && habit.steps_checked.length > 0;
}

async function toggleHabit(box, habit, day, step) {
  if (checking) {
    syncCheckbox(box, habit, step);
    return;
  }
  checking = true;
  const id = box.id;
  const hadFocus = document.activeElement === box;
  const completed = box.checked;
  const checks = () => byId("checklist").querySelectorAll('input[type="checkbox"]');
  for (const input of checks()) input.disabled = true;
  try {
    const body = { completed, revision: habit.revision };
    if (step !== null) body.step = step;
    await write("/api/days/" + day + "/items/" + habit.id, "PUT", body);
    notify("");
  } catch (error) {
    syncCheckbox(box, habit, step);
    notify(error.message, true);
  } finally {
    await loadDashboard();
    checking = false;
    for (const input of checks()) input.disabled = false;
    if (hadFocus && document.activeElement === document.body) byId(id)?.focus({ preventScroll: true });
  }
}

function percentage({ done, total }) {
  if (done === total) return "100%";
  const percent = Math.round(100 * done / total);
  if (percent === 100) return ">99%";
  if (done && !percent) return "<1%";
  return percent + "%";
}

function progressLabel(day) {
  return day ? day.done + "/" + day.total + " · " + percentage(day) : "Nothing due";
}

function paintSquare(button, day) {
  if (!day) button.classList.add("rest");
  else if (day.done === day.total) button.classList.add("perfect");
  else if (!day.done) button.dataset.level = "0";
  else {
    const level = 3 * day.done / day.total;
    const low = Math.floor(level) + 1;
    button.style.backgroundColor = "color-mix(in srgb, var(--level-" + low + "), var(--level-" +
      (low + 1) + ") " + ((level % 1) * 100) + "%)";
  }
}

function scrollHeatmap() {
  const scroll = byId("heatmap-scroll");
  scroll.scrollLeft = scroll.scrollWidth;
}

function updateSelectedSquare(date) {
  const grid = byId("heatmap-grid");
  grid.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
  grid.querySelector('[data-activity-date="' + date + '"]')?.setAttribute("aria-pressed", "true");
  byId("heatmap-detail").textContent = fullDate.format(utcDate(date)) + " · " + progressLabel(dashboard[flow][date])
    + " · Tasks " + progressLabel(dashboard.task_progress[date]) + " · Habits " + progressLabel(dashboard.habit_progress[date]);
}

function renderHeatmap() {
  const { today } = dashboard;
  const progress = dashboard[flow];
  const grid = byId("heatmap-grid");
  const nextKey = today + JSON.stringify(progress);
  const stats = flowStats(progress, today);
  byId("activity-total").textContent = stats.total ? percentage(stats) + " · 365 days" : "Last 365 days";
  byId("perfect-days").textContent = stats.perfect;
  byId("current-streak").textContent = stats.current;
  byId("best-streak").textContent = stats.best;
  const first = shiftDate(today, -364);
  if (heatmapDate < first) heatmapDate = today;
  if (nextKey !== heatmapKey) {
    const focused = document.activeElement?.dataset.activityDate;
    const start = shiftDate(first, -mondayIndex(first));
    const columns = Math.ceil((365 + mondayIndex(first)) / 7);
    const months = [];
    const cells = [];
    let previousMonth;
    if (!heatmapCursor || heatmapCursor < first) heatmapCursor = heatmapDate;
    for (let column = 0; column < columns; column++) {
      const week = shiftDate(start, column * 7);
      const labelDate = column === 0 ? first : week;
      const month = labelDate.slice(0, 7);
      const hasRoom = column > 0 || shiftDate(week, 14).startsWith(month);
      months.push(element("span", "", month !== previousMonth && hasRoom ? monthFormat.format(utcDate(labelDate)) : ""));
      previousMonth = month;
      for (let row = 0; row < 7; row++) {
        const day = shiftDate(week, row);
        if (day < first || day > today) {
          cells.push(element("span"));
          continue;
        }
        const button = element("button");
        button.type = "button";
        paintSquare(button, progress[day]);
        button.dataset.activityDate = day;
        button.title = fullDate.format(utcDate(day)) + " · " + progressLabel(progress[day]);
        button.setAttribute("aria-label", button.title);
        button.setAttribute("aria-pressed", "false");
        button.tabIndex = day === heatmapCursor ? 0 : -1;
        button.addEventListener("focus", () => {
          grid.querySelector('[tabindex="0"]')?.setAttribute("tabindex", "-1");
          button.tabIndex = 0;
          heatmapCursor = day;
        });
        button.addEventListener("click", () => {
          heatmapDate = day;
          updateSelectedSquare(day);
        });
        cells.push(button);
      }
    }
    byId("heatmap-months").replaceChildren(...months);
    grid.replaceChildren(...cells);
    if (focused) grid.querySelector('[data-activity-date="' + focused + '"]')?.focus({ preventScroll: true });
    if (keepHeatmapAtEnd) scrollHeatmap();
    heatmapKey = nextKey;
  }
  updateSelectedSquare(heatmapDate);
}

function habitMeta(habit) {
  const cadence = {
    daily: "Every day",
    weekly: habit.weekdays.map((day) => shortDays[day]).join(", "),
    once: habit.scheduled_date ? dueDate.format(utcDate(habit.scheduled_date)) : "One time",
  }[habit.frequency];
  return habit.steps.length ? cadence + " · " + habit.steps.length + (habit.steps.length === 1 ? " subtask" : " subtasks") : cadence;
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

function renderLibrary(habits) {
  const library = byId("library");
  if (!habits.length) {
    library.replaceChildren(element("p", "empty", "Create a habit to add it to your daily checklist."));
    return;
  }
  const list = element("div", "library-list");
  for (const habit of habits) {
    list.append(element("div", "library-row",
      element("div", "library-name",
        element("strong", "", habit.title),
        element("span", "habit-meta", habitMeta(habit)),
      ),
      element("div", "library-actions",
        iconButton("pencil", "Edit " + habit.title, () => openHabit(habit)),
        iconButton("delete", "Delete " + habit.title, () => deleteHabit(habit)),
      ),
    ));
  }
  library.replaceChildren(list);
}

async function deleteHabit(habit) {
  if (!window.confirm("Delete “" + habit.title + "” and all its check-ins from Flow State? This cannot be undone.")) return;
  try {
    await write("/api/items/" + habit.id, "DELETE", { revision: habit.revision });
    notify("Habit deleted.");
  } catch (error) {
    notify(error.message, true);
  } finally {
    await Promise.all([loadLibrary(), loadDashboard()]);
  }
}

function updateFrequency() {
  const value = byId("frequency").value;
  byId("date-field").hidden = value !== "once";
  byId("scheduled-date").required = value === "once";
  byId("weekday-field").hidden = value !== "weekly";
}

function addStep(name = "", focus = false) {
  const fields = byId("step-fields");
  if (fields.children.length >= 30) return;
  const input = element("input");
  input.maxLength = 120;
  input.placeholder = "Subtask name";
  input.setAttribute("aria-label", "Subtask name");
  input.value = name;
  const remove = iconButton("close", "Remove subtask", () => {
    row.remove();
    byId("add-step").disabled = false;
    (fields.querySelector("input") || byId("add-step")).focus();
  });
  const row = element("div", "step-field", input, remove);
  fields.append(row);
  byId("add-step").disabled = fields.children.length >= 30;
  if (focus) input.focus();
}

function openHabit(habit = null) {
  if (!dashboard) {
    notify("Daycraft is loading. Try again in a moment.");
    loadDashboard();
    return;
  }
  editingHabit = habit;
  const form = byId("habit-form");
  form.reset();
  byId("habit-editor-title").textContent = habit ? "Edit habit" : "New habit";
  byId("habit-name").value = habit?.title || "";
  byId("frequency").value = habit?.frequency || "daily";
  const date = byId("scheduled-date");
  date.value = habit?.scheduled_date || dashboard.today;
  date.min = habit?.scheduled_date && habit.scheduled_date < dashboard.today ? habit.scheduled_date : dashboard.today;
  for (const option of byId("weekday-options").querySelectorAll("input")) {
    option.checked = habit?.weekdays.includes(Number(option.value)) || false;
  }
  byId("step-fields").replaceChildren();
  byId("add-step").disabled = false;
  for (const name of habit?.steps || []) addStep(name);
  showError("habit-error");
  updateFrequency();
  byId("habit-editor").showModal();
}

async function saveHabit(event) {
  event.preventDefault();
  if (savingHabit) return;
  const form = event.currentTarget;
  const body = {
    title: form.elements.title.value.trim(),
    frequency: form.elements.frequency.value,
    scheduled_date: form.elements.scheduled_date.value,
    weekdays: [...byId("weekday-options").querySelectorAll("input:checked")].map((box) => Number(box.value)),
    steps: [...byId("step-fields").querySelectorAll("input")].map((field) => field.value.trim()).filter(Boolean),
  };
  if (body.frequency === "weekly" && !body.weekdays.length) {
    showError("habit-error", "Select at least one weekday.");
    byId("weekday-options").querySelector("input").focus();
    return;
  }
  const habit = editingHabit;
  if (habit) body.revision = habit.revision;
  savingHabit = true;
  byId("save-habit").disabled = true;
  showError("habit-error");
  try {
    await write(habit ? "/api/items/" + habit.id : "/api/items", habit ? "PUT" : "POST", body);
    byId("habit-editor").close();
    notify(habit ? "Habit updated." : "Habit added.");
    await Promise.all([loadDashboard(), loadLibrary()]);
  } catch (error) {
    showError("habit-error", error.message);
  } finally {
    savingHabit = false;
    byId("save-habit").disabled = false;
  }
}

function syncView() {
  const hash = location.hash.slice(1).split("/")[0];
  const next = { projects: "projects", settings: "settings", home: "home", builder: "builder", habits: "habits", activity: "activity", items: "habits" }[hash] || "home";
  if (view && next !== view) window.scrollTo(0, 0);
  view = next;
  byId("main").dataset.view = view;
  byId("home-view").hidden = view !== "home";
  byId("projects-view").hidden = view !== "projects";
  byId("settings-view").hidden = view !== "settings";
  if (view === "projects" || view === "settings") workspace.enter();
  byId("builder-view").hidden = view !== "builder";
  byId("habits-view").hidden = view !== "habits";
  byId("activity-heading").hidden = view !== "activity";
  byId("flow-panel").hidden = view !== "home" && view !== "activity";
  for (const link of document.querySelectorAll("[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (view === "habits") loadLibrary();
  if (view === "builder") builder.enter();
  if (view === "home") { loadSchedule(); renderLive(); }
  if ((view === "home" || view === "activity") && keepHeatmapAtEnd) scrollHeatmap();
}

function setThemeControl() {
  const light = document.documentElement.dataset.theme === "light";
  byId("theme-toggle").querySelector("use").setAttribute("href", light ? "#moon" : "#sun");
  const description = light ? "Switch to dark theme" : "Switch to light theme";
  byId("theme-toggle").setAttribute("aria-label", description);
  byId("theme-toggle").title = description;
  document.querySelector('meta[name="theme-color"]').content = light ? "#f1f2ef" : "#131416";
}

byId("theme-toggle").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  write("/api/preferences","PUT",{theme}).catch(e=>notify(e.message,true));
  try {
    localStorage.setItem("daycraft-theme", theme);
  } catch {
    // The theme still applies for the current page.
  }
  setThemeControl();
});

for (const [index, name] of shortDays.entries()) {
  const option = element("input");
  option.type = "checkbox";
  option.value = String(index);
  option.setAttribute("aria-label", weekdays[index]);
  byId("weekday-options").append(element("label", "", option, element("span", "", name)));
}

byId("heatmap-scroll").addEventListener("scroll", (event) => {
  const container = event.currentTarget;
  keepHeatmapAtEnd = container.scrollWidth - container.clientWidth - container.scrollLeft < 5;
});
byId("heatmap-grid").addEventListener("keydown", (event) => {
  const offset = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7 }[event.key];
  const from = event.target.dataset.activityDate;
  if (!offset || !from) return;
  event.preventDefault();
  const next = shiftDate(from, offset);
  byId("heatmap-grid").querySelector('[data-activity-date="' + next + '"]')?.focus();
});
byId("new-habit").addEventListener("click", () => openHabit());
byId("frequency").addEventListener("change", updateFrequency);
byId("add-step").addEventListener("click", () => addStep("", true));
byId("habit-form").addEventListener("submit", saveHabit);
for (const button of document.querySelectorAll("[data-close]")) {
  button.addEventListener("click", () => {
    if (button.dataset.close !== "habit-editor" || !savingHabit) byId(button.dataset.close).close();
  });
}
byId("habit-editor").addEventListener("cancel", (event) => {
  if (savingHabit) event.preventDefault();
});
document.querySelector(".skip-link").addEventListener("click", (event) => {
  event.preventDefault();
  byId("main").focus();
});
window.addEventListener("hashchange", syncView);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !checking && !savingHabit) {
    loadDashboard();
    if (view === "habits") loadLibrary();
    if (view === "home") { loadSchedule(); renderLive(); }
  }
});
if (!document.body.hasAttribute("data-desktop")) setInterval(() => {
  if (!document.hidden && !checking && !savingHabit) {
    loadDashboard();
    if (view === "home") { loadSchedule(); renderLive(); }
  }
}, 30000);
function minuteTick() {
  if (!document.hidden && dashboard) {
    const localDate = new Intl.DateTimeFormat("sv-SE", { timeZone: dashboard.timezone }).format(new Date());
    if (localDate !== dashboard.today && !checking && !savingHabit) loadDashboard();
    else if (view === "home") renderLive();
  }
  setTimeout(minuteTick, 60000 - Date.now() % 60000);
}
minuteTick();
setThemeControl();
// Carry v3 browser-only settings into the first portable backup.
try {
  const current = document.documentElement.dataset;
  const prefs = {};
  if (!current.preferred && localStorage.getItem("daycraft-theme")) prefs.theme = current.theme;
  const oldZoom = localStorage.getItem("daycraft-builder-zoom");
  if (!current.zoom && ["0","100","150","200"].includes(oldZoom)) prefs.zoom = oldZoom;
  if (Object.keys(prefs).length) write("/api/preferences", "PUT", prefs).catch(e=>notify(e.message,true));
} catch { /* Local storage is optional. */ }
syncView();
if (view !== "projects" && view !== "settings") loadDashboard();
