import { element } from "./ui.js";

// Move within the visible slots so filtering never displaces a hidden task.
export function reordered(previous, visible, from, to) {
  const moved = [...visible];
  moved.splice(to, 0, ...moved.splice(from, 1));
  const slots = new Set(visible);
  let index = 0;
  return previous.map((id) => (slots.has(id) ? moved[index++] : id));
}

export function grip(node, id, name, getOrder, save, horizontal = false) {
  node.dataset.sortId = id;
  const handle = element("button", "grip", "⠿");
  handle.type = "button";
  handle.title = "Drag or use arrow keys to reorder " + name;
  handle.setAttribute("aria-label", handle.title);
  node.prepend(handle);
  const siblings = () => Array.from(node.parentNode.querySelectorAll(":scope > [data-sort-id]"));
  async function move(items, to) {
    const from = items.indexOf(node);
    if (from === to || to < 0 || to >= items.length) return;
    const previous = getOrder();
    const ids = reordered(
      previous,
      items.map((n) => Number(n.dataset.sortId)),
      from,
      to,
    );
    await save({ previous, ids });
    const container = document.querySelector(horizontal ? ".area-tabs" : "#projects-view .checklist-items");
    container?.querySelector('[data-sort-id="' + id + '"] .grip')?.focus();
  }
  handle.onkeydown = (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const items = siblings();
    move(items, items.indexOf(node) + step);
  };
  handle.onpointerdown = (e) => {
    if (e.button !== 0 || !e.isPrimary || node.parentNode.querySelector(".area-placeholder")) return;
    const items = siblings();
    if (horizontal) return dragArea(e, node, items, move);
    handle.setPointerCapture(e.pointerId);
    const from = items.indexOf(node);
    let target = from,
      frame,
      x = e.clientX,
      y = e.clientY;
    node.classList.add("dragging");
    function updateTarget() {
      const hit = document.elementFromPoint(x, y)?.closest("[data-sort-id]");
      const i = items.indexOf(hit);
      if (i >= 0 && i !== target) {
        delete items[target].dataset.drop;
        target = i;
        if (i !== from) hit.dataset.drop = i > from ? "after" : "before";
      }
    }
    function track() {
      updateTarget();
      if (y < 45 || y > innerHeight - 45) window.scrollBy(0, y < 45 ? -10 : 10);
      frame = requestAnimationFrame(track);
    }
    handle.onpointermove = (event) => {
      x = event.clientX;
      y = event.clientY;
    };
    track();
    function finish(event) {
      cancelAnimationFrame(frame);
      if (event.type === "pointerup") {
        x = event.clientX;
        y = event.clientY;
        updateTarget();
      }
      delete items[target].dataset.drop;
      node.classList.remove("dragging");
      handle.onpointerup = handle.onlostpointercapture = handle.onpointermove = null;
      if (event.type === "pointerup") move(items, target);
    }
    handle.onpointerup = handle.onlostpointercapture = finish;
  };
}

// Capture on the strip so moving the placeholder never interrupts the pointer stream.
function dragArea(start, node, items, move) {
  const strip = node.parentElement;
  const from = items.indexOf(node);
  const slots = items.map((item) => item.getBoundingClientRect());
  const origin = slots[from];
  const scroll = window.scrollY;
  const animate = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  let preview,
    frame,
    target = from,
    pointer = start;

  function shift(to) {
    if (to === target) return;
    const before = items.map((item) => item.getBoundingClientRect());
    const others = items.filter((item) => item !== node);
    strip.insertBefore(node, others[to] || others.at(-1).nextSibling);
    target = to;
    if (!animate) return;
    for (const item of others) item.getAnimations().forEach((animation) => animation.cancel());
    const after = items.map((item) => item.getBoundingClientRect());
    items.forEach((item, i) => {
      const dx = before[i].left - after[i].left;
      const dy = before[i].top - after[i].top;
      if (item !== node && (dx || dy)) {
        item.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], {
          duration: 160,
          easing: "ease-out",
        });
      }
    });
  }

  function draw() {
    const x = pointer.clientX;
    const y = pointer.clientY;
    const left = origin.left + x - start.clientX;
    const top = origin.top + y - start.clientY;
    preview.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
    // Use the original slots, so sliding tabs cannot trigger another swap.
    const pageY = y + window.scrollY - scroll;
    const to = slots.findIndex(
      (r) => x >= r.left - 2 && x <= r.right + 2 && pageY >= r.top - 2 && pageY <= r.bottom + 2,
    );
    if (to >= 0) shift(to);
  }

  function track() {
    if (!strip.isConnected) return finish();
    draw();
    const y = pointer.clientY;
    if (y < 45 || y > innerHeight - 45) window.scrollBy(0, y < 45 ? -10 : 10);
    frame = requestAnimationFrame(track);
  }

  async function finish(event) {
    listeners.abort();
    cancelAnimationFrame(frame);
    if (strip.hasPointerCapture(start.pointerId)) strip.releasePointerCapture(start.pointerId);
    if (!preview) return;
    if (event?.type === "pointerup") {
      pointer = event;
      draw();
    } else {
      shift(from);
    }
    const drop = node.getBoundingClientRect();
    if (animate && strip.isConnected) {
      const landing = preview.animate(
        [
          { transform: preview.style.transform },
          { transform: `translate3d(${drop.left}px, ${drop.top}px, 0)`, boxShadow: "none" },
        ],
        { duration: 130, easing: "ease-out" },
      );
      await landing.finished.catch(() => {});
    }
    preview.remove();
    node.classList.remove("area-placeholder");
    if (strip.isConnected && target !== from) move(items, target);
  }

  strip.setPointerCapture(start.pointerId);
  strip.addEventListener(
    "pointermove",
    (event) => {
      if (event.pointerId !== start.pointerId) return;
      pointer = event;
      if (preview || Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) < 4) return;
      preview = node.cloneNode(true);
      preview.inert = true;
      preview.removeAttribute("data-sort-id");
      preview.classList.add("area-preview");
      preview.style.width = origin.width + "px";
      preview.style.height = origin.height + "px";
      document.body.append(preview);
      node.classList.add("area-placeholder");
      track();
    },
    options,
  );
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
    strip.addEventListener(
      type,
      (event) => {
        if (event.pointerId === start.pointerId) finish(event);
      },
      options,
    );
  }
  window.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "Escape") finish();
    },
    options,
  );
  window.addEventListener("blur", finish, options);
}
