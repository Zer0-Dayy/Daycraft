import test from "node:test";
import assert from "node:assert/strict";
import { flowStats, place, upcoming } from "../daycraft/static/planner.js";

function block(start, duration, day = 0) {
  return { title: "Lecture", day, start, duration, color: "#123abc" };
}

test("splitting keeps both sides, even one minute, and leaves the input unchanged", () => {
  const old = Object.freeze(block(480, 240));
  const other = block(480, 240, 1);
  const inserted = block(481, 60);
  const result = place([old, other], inserted);
  assert.deepEqual(result.changed.get(old), [block(480, 1), block(541, 179)]);
  assert.deepEqual(result.blocks, [block(480, 1), block(541, 179), other, inserted]);
  assert.deepEqual(result.removed, []);
});

test("trim multiple overlaps, flag covered blocks, preserve adjacent blocks", () => {
  const old = [0, 60, 120, 180, 240].map((start) => block(start, 60));
  const inserted = block(30, 180);
  const result = place(old, inserted);
  assert.deepEqual(result.removed, old.slice(1, 3));
  assert.deepEqual(result.blocks, [block(0, 30), block(210, 30), old[4], inserted]);
  assert.equal(place(old, block(300, 1)).changed.size, 0);
});

test("moving and resizing exclude the source while copying retains it", () => {
  const old = block(60, 120);
  const next = block(120, 120);
  assert.deepEqual(place([old], next, old).blocks, [next]);
  assert.deepEqual(place([old], next).blocks, [block(60, 60), next]);
  assert.deepEqual(place([old], block(60, 60), old).removed, []);
});

test("streaks span off days and New Year, incomplete today does not end a streak", () => {
  const full = { done: 2, total: 2 };
  const days = {
    "2027-01-04": { done: 1, total: 3 }, "2026-12-30": full, "2027-01-01": full,
  };
  assert.deepEqual(flowStats(days, "2027-01-04"), { perfect: 2, current: 2, best: 2, done: 5, total: 7 });
  assert.equal(flowStats(days, "2027-01-05").current, 0);
  days["2027-01-05"] = full;
  assert.equal(flowStats(days, "2027-01-05").current, 1);
  assert.equal(flowStats({}, "2027-01-05").perfect, 0);
});

test("Now and Next respects start, end, empty days and Sunday rollover", () => {
  const monday = block(480, 60);
  const sunday = block(1320, 120, 6);
  const week = [sunday, monday];
  assert.deepEqual(upcoming(week, 6, 1439), { current: sunday, next: monday, wait: 481 });
  assert.deepEqual(upcoming(week, 0, 0), { current: undefined, next: monday, wait: 480 });
  assert.equal(upcoming(week, 0, 480).current, monday);
  assert.equal(upcoming(week, 0, 540).current, undefined);
  assert.equal(upcoming([monday], 0, 480).wait, 7 * 1440);
});
