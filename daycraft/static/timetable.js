import { hexColor } from "./colors.js";
import { place } from "./planner.js";
import { byId, element, mondayIndex, shiftDate, shortDays, utcDate, weekdays } from "./ui.js";

const shortDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
const minutesInHour = 60;
const snapMinutes = 15;
const timetableObservers = new WeakMap();

export function timeLabel(minutes) {
  const hours = String(Math.floor(minutes / minutesInHour)).padStart(2, "0");
  const mins = String(minutes % minutesInHour).padStart(2, "0");
  return hours + ":" + mins;
}

export function parseTime(value) {
  const match = /^(\d{1,2}):(\d{2})$/.exec(value.trim());
  if (!match) return NaN;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (minutes >= 60 || hours > 24 || (hours === 24 && minutes !== 0)) return NaN;
  return hours * 60 + minutes;
}

export function clockRange(start, end) {
  return timeLabel(start) + "–" + timeLabel(end);
}

export function blockRange(block) {
  return clockRange(block.start, block.start + block.duration);
}

export function currentWeek(today) {
  const monday = shiftDate(today, -mondayIndex(today));
  return Array.from({ length: 7 }, (_, weekday) => {
    const date = shiftDate(monday, weekday);
    return { date, weekday, today: date === today };
  });
}

function offsetMinutes(minutes, schedule) {
  return 100 * (minutes - schedule.start) / (schedule.end - schedule.start);
}

function positionBlock(button, block, schedule) {
  button.style.left = offsetMinutes(block.start, schedule) + "%";
  button.style.width = 100 * block.duration / (schedule.end - schedule.start) + "%";
}

function makeBlock(block, schedule, day, handlers) {
  const name = element("span", "block-name", block.title);
  const time = element("span", "block-time", blockRange(block));
  const button = element("button", "time-block", name, time);
  button.type = "button";
  button.dataset.color = block.color;
  button.style.setProperty("--block-color", hexColor(block.color));
  button.classList.toggle("tight", block.duration < 16);
  button.title = block.title + " · " + blockRange(block);
  button.setAttribute("aria-label", block.title + ", " + weekdays[day.weekday] + ", " + blockRange(block));
  positionBlock(button, block, schedule);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    handlers.openBlock(block, day);
  });
  if (handlers.dropBlock) {
    for (const side of ["left", "right"]) {
      const handle = element("span", "resize-edge " + side);
      handle.setAttribute("aria-hidden", "true");
      handle.dataset.resize = side;
      button.append(handle);
    }
    button.addEventListener("contextmenu", (event) => event.preventDefault());
  }
  return button;
}

function ticks(schedule) {
  const marks = [schedule.start];
  for (let mark = Math.ceil((schedule.start + 1) / 60) * 60; mark < schedule.end; mark += 60) {
    marks.push(mark);
  }
  marks.push(schedule.end);
  return marks;
}

function fitTimeLabels(labels, marks, minutes, width) {
  for (const label of labels) label.hidden = false;
  const bounds = labels.map((label) => label.getBoundingClientRect());
  const labelWidth = Math.max(...bounds.map((label) => label.width));
  const hourWidth = width * minutesInHour / minutes;
  const stride = [1, 2, 3, 4, 6, 12].find((hours) => hours * hourWidth >= labelWidth + 8) ?? 24;
  for (let index = 1; index < bounds.length - 1; index++) {
    labels[index].hidden = marks[index] % (stride * minutesInHour) !== 0 ||
      bounds[index].left < bounds[0].right + 4 ||
      bounds[index].right > bounds.at(-1).left - 4;
  }
}

export function renderTimetable(host, schedule, days, handlers, zoom = 100) {
  const sheet = element("div", "timetable-sheet");
  const minutes = schedule.end - schedule.start;
  sheet.classList.toggle("editor-timeline", Boolean(handlers.addBlock));
  sheet.classList.toggle("fit-timetable", zoom === 0);
  sheet.style.setProperty("--track-width", Math.max(180, minutes * zoom / 100) + "px");

  const clock = element("div", "timeline-track");
  const marks = ticks(schedule);
  const labels = marks.map((mark) => {
    const edge = mark === schedule.start ? " start" : mark === schedule.end ? " end" : "";
    const label = element("span", "timeline-label" + edge, timeLabel(mark));
    label.style.left = offsetMinutes(mark, schedule) + "%";
    clock.append(label);
    return label;
  });
  const cards = new Map();
  sheet.append(element("div", "timeline-row timeline-ruler", element("div", "day-cell ruler-day", "Day"), clock));

  for (const day of days) {
    const weekday = day.weekday;
    const dayCell = element("div", "day-cell",
      element("span", "day-name day-long", weekdays[weekday]),
      element("span", "day-name day-short", shortDays[weekday]),
    );
    if (day.date) dayCell.append(element("span", "day-date", shortDate.format(utcDate(day.date))));
    if (day.today) dayCell.setAttribute("aria-current", "date");
    const track = element("div", "timeline-track");
    track.dataset.day = String(weekday);
    for (const mark of marks.slice(1, -1)) {
      const line = element("span", "timeline-rule");
      line.style.left = offsetMinutes(mark, schedule) + "%";
      track.append(line);
    }
    const blocks = schedule.blocks.filter((block) => block.day === weekday).sort((a, b) => a.start - b.start);
    for (const block of blocks) {
      const card = makeBlock(block, schedule, day, handlers);
      cards.set(block, card);
      track.append(card);
    }
    if (handlers.addBlock) {
      track.addEventListener("click", (event) => {
        const rect = track.getBoundingClientRect();
        const raw = schedule.start + (event.clientX - rect.left) * (schedule.end - schedule.start) / rect.width;
        const start = Math.min(schedule.end - 1, Math.max(schedule.start, Math.floor(raw / snapMinutes) * snapMinutes));
        handlers.addBlock(weekday, start);
      });
    }
    const row = element("div", "timeline-row", dayCell, track);
    if (day.today) row.dataset.today = "true";
    sheet.append(row);
  }
  if (handlers.dropBlock) {
    for (const [block, button] of cards) addDragHandler(button, block, schedule, cards, handlers);
  }
  timetableObservers.get(host)?.disconnect();
  host.replaceChildren(sheet);
  const observer = new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (!width) return;
    fitTimeLabels(labels, marks, minutes, width);
    for (const [{ duration }, card] of cards) {
      card.classList.toggle("tight", width * duration / minutes < 28);
    }
  });
  observer.observe(clock);
  timetableObservers.set(host, observer);
}

function addDragHandler(button, block, schedule, cards, handlers) {
  button.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "mouse" || ![0, 2].includes(event.button)) return;
    const copy = event.button === 2;
    const track = button.parentElement;
    const rect = track.getBoundingClientRect();
    const tracks = [...track.closest(".timetable-sheet").querySelectorAll(".timeline-track[data-day]")];
    const edge = !copy && event.target.dataset.resize;
    const listener = new AbortController();
    const pointerId = event.pointerId;
    const downX = event.clientX;
    const downY = event.clientY;
    let candidate = block;
    let moved = false;

    const ghosts = [];
    const hidden = [];
    const label = element("span", "drag-label");

    function clearPreview() {
      for (const ghost of ghosts) ghost.remove();
      for (const card of hidden) card.style.visibility = "";
      hidden.length = ghosts.length = 0;
      label.remove();
    }

    function hide(card) {
      card.style.visibility = "hidden";
      hidden.push(card);
    }

    function ghost(source, value, active) {
      const card = source.cloneNode(true);
      card.style.visibility = "";
      card.tabIndex = -1;
      card.setAttribute("aria-hidden", "true");
      card.classList.add("preview");
      card.classList.toggle("dragging", active);
      card.classList.toggle("tight", value.duration * rect.width / (schedule.end - schedule.start) < 28);
      card.querySelector(".block-time").textContent = blockRange(value);
      positionBlock(card, value, schedule);
      tracks[value.day].append(card);
      ghosts.push(card);
    }

    function preview(move) {
      clearPreview();
      const { changed, removed } = place(schedule.blocks, candidate, copy ? undefined : block);
      if (!copy) hide(button);
      for (const [old, pieces] of changed) {
        const card = cards.get(old);
        hide(card);
        for (const piece of pieces) ghost(card, piece, false);
      }
      ghost(button, candidate, true);
      label.textContent = (copy ? "Copy · " : "") + weekdays[candidate.day] + " · " + blockRange(candidate)
        + (removed.length ? " · Replaces " + removed.length : "");
      document.body.append(label);
      label.style.left = Math.max(4, Math.min(move.clientX + 12, innerWidth - label.offsetWidth - 6)) + "px";
      label.style.top = Math.max(4, move.clientY - 44) + "px";
    }

    button.setPointerCapture(pointerId);
    button.addEventListener("pointermove", (move) => {
      if (move.pointerId !== pointerId) return;
      const dx = move.clientX - downX;
      const dy = move.clientY - downY;
      if (!moved && Math.hypot(dx, dy) < 5) return;
      moved = true;
      const delta = Math.round(dx * (schedule.end - schedule.start) / rect.width / snapMinutes) * snapMinutes;
      candidate = { ...block };

      if (edge === "left") {
        const end = block.start + block.duration;
        candidate.start = Math.max(schedule.start, Math.min(end - 1, block.start + delta));
        candidate.duration = end - candidate.start;
      } else if (edge === "right") {
        candidate.duration = Math.max(1, Math.min(schedule.end - block.start, block.duration + delta));
      } else {
        candidate.start = Math.max(schedule.start, Math.min(schedule.end - block.duration, block.start + delta));
        const destination = tracks.find((row) => {
          const bounds = row.getBoundingClientRect();
          return move.clientY >= bounds.top && move.clientY < bounds.bottom;
        }) || track;
        candidate.day = Number(destination.dataset.day);
      }
      preview(move);
    }, { signal: listener.signal });

    function finish(up) {
      if (up.pointerId != null && up.pointerId !== pointerId) return;
      listener.abort();
      clearPreview();
      if (button.hasPointerCapture(pointerId)) button.releasePointerCapture(pointerId);
      if (moved && up.type === "pointerup") handlers.dropBlock(candidate, block, copy);
      else if (up.type === "keydown" && !copy) {
        // Cancel the synthetic click that may follow a cancelled left drag.
        const stop = (click) => { click.stopImmediatePropagation(); };
        button.addEventListener("click", stop, { capture: true, once: true });
        window.addEventListener("pointerup", () => {
          setTimeout(() => button.removeEventListener("click", stop, true), 0);
        }, { once: true });
      }
    }
    window.addEventListener("keydown", (key) => {
      if (key.key === "Escape" || key.ctrlKey || key.metaKey) finish(key);
    }, { signal: listener.signal });
    window.addEventListener("blur", finish, { signal: listener.signal });
    button.addEventListener("pointerup", finish, { signal: listener.signal });
    button.addEventListener("pointercancel", finish, { signal: listener.signal });
    button.addEventListener("lostpointercapture", finish, { signal: listener.signal });
  });
}

export function showBlockDetails(block, day) {
  byId("block-detail-title").textContent = block.title;
  byId("block-detail-day").textContent = weekdays[day.weekday] + ", " + shortDate.format(utcDate(day.date));
  byId("block-detail-time").textContent = blockRange(block) + " · " + block.duration + " min";
  byId("block-detail").showModal();
}
