import test from "node:test";
import assert from "node:assert/strict";
import { reordered } from "../daycraft/static/reorder.js";

test("dragging filtered tasks keeps hidden slots and the original order snapshot", () => {
  const previous = [1, 2, 3, 4, 5];
  assert.deepEqual(reordered(previous, [1, 3, 5], 0, 2), [3, 2, 5, 4, 1]);
  assert.deepEqual(reordered(previous, [1, 3, 5], 2, 0), [5, 2, 1, 4, 3]);
  assert.deepEqual(previous, [1, 2, 3, 4, 5]);
});
