// A move replaces its original. A copy is a new insertion, so the source
// participates in clipping just like any other block on the target day.
export function place(blocks, candidate, original) {
  const end = candidate.start + candidate.duration;
  const result = [];
  const removed = [];
  const changed = new Map();
  for (const block of blocks) {
    if (block === original) continue;
    const until = block.start + block.duration;
    if (block.day !== candidate.day || until <= candidate.start || block.start >= end) {
      result.push(block);
      continue;
    }
    const pieces = [];
    if (block.start < candidate.start) pieces.push({ ...block, duration: candidate.start - block.start });
    if (until > end) pieces.push({ ...block, start: end, duration: until - end });
    if (!pieces.length) removed.push(block);
    changed.set(block, pieces);
    result.push(...pieces);
  }
  result.push(candidate);
  return { blocks: result, removed, changed };
}

export function upcoming(blocks, weekday, minute) {
  let current;
  let next;
  let wait = Infinity;
  for (const block of blocks) {
    const offset = (block.day - weekday + 7) % 7;
    if (!offset && block.start <= minute && minute < block.start + block.duration) current = block;
    let distance = offset * 1440 + block.start - minute;
    if (distance <= 0) distance += 7 * 1440;
    if (distance < wait) {
      next = block;
      wait = distance;
    }
  }
  return { current, next, wait };
}

export function flowStats(progress, today) {
  let done = 0, total = 0, perfect = 0, current = 0, best = 0;
  // Only dates with at least one due unit appear in progress.
  for (const date of Object.keys(progress).sort()) {
    const day = progress[date];
    done += day.done;
    total += day.total;
    if (day.done === day.total) {
      perfect++;
      current++;
      best = Math.max(best, current);
    } else if (date !== today) {
      current = 0;
    }
  }
  return { done, total, perfect, current, best };
}
