import { byId, element, mondayIndex, shiftDate, shortDays, utcDate, weekdays } from "./ui.js";

const shortDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
const minutesInHour = 60;
const snapMinutes = 15;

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

export function upcomingDays(today) {
  return Array.from({ length: 7 }, (_, offset) => {
    const date = shiftDate(today, offset);
    return { date, weekday: mondayIndex(date), today: offset === 0 };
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
    addDragHandler(button, block, schedule, time, handlers);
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

export function renderTimetable(host, schedule, days, handlers) {
  const sheet = element("div", "timetable-sheet");
  sheet.classList.toggle("editor-timeline", Boolean(handlers.addBlock));
  sheet.style.setProperty("--track-width", Math.max(180, schedule.end - schedule.start) + "px");

  const clock = element("div", "timeline-track");
  const marks = ticks(schedule);
  for (const mark of marks) {
    const atEnd = mark === schedule.end;
    const atStart = mark === schedule.start;
    if (!atStart && !atEnd && (mark - schedule.start < 55 || schedule.end - mark < 55)) continue;
    const edge = atStart ? " start" : atEnd ? " end" : "";
    const label = element("span", "timeline-label" + edge, timeLabel(mark));
    label.style.left = offsetMinutes(mark, schedule) + "%";
    clock.append(label);
  }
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
    for (const block of blocks) track.append(makeBlock(block, schedule, day, handlers));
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
  host.replaceChildren(sheet);
}

function addDragHandler(button, block, schedule, time, handlers) {
  button.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    const track = button.parentElement;
    const rect = track.getBoundingClientRect();
    const tracks = [...track.closest(".timetable-sheet").querySelectorAll(".timeline-track[data-day]")];
    const edge = event.target.dataset.resize;
    const listener = new AbortController();
    const pointerId = event.pointerId;
    const downX = event.clientX;
    const downY = event.clientY;
    let candidate = block;
    let moved = false;

    button.setPointerCapture(pointerId);
    button.addEventListener("pointermove", (move) => {
      if (move.pointerId !== pointerId) return;
      const dx = move.clientX - downX;
      const dy = move.clientY - downY;
      if (!moved && Math.hypot(dx, dy) < 5) return;
      moved = true;
      const delta = Math.round(dx * (schedule.end - schedule.start) / rect.width / snapMinutes) * snapMinutes;
      candidate = { ...block };
      let shiftY = 0;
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
        shiftY = destination.getBoundingClientRect().top - rect.top;
      }
      button.classList.add("dragging");
      button.classList.toggle("drag-conflict", Boolean(handlers.conflict(candidate, block)));
      button.style.transform = "translateY(" + shiftY + "px)";
      positionBlock(button, candidate, schedule);
      time.textContent = blockRange(candidate);
    }, { signal: listener.signal });

    function finish(up) {
      if (up.pointerId !== pointerId) return;
      listener.abort();
      if (!moved) return;
      button.style.transform = "";
      button.classList.remove("dragging", "drag-conflict");
      positionBlock(button, block, schedule);
      time.textContent = blockRange(block);
      if (up.type === "pointerup") handlers.dropBlock(candidate, block);
    }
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
