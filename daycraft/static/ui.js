export const byId = (id) => document.getElementById(id);
export const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const shortDays = weekdays.map((day) => day.slice(0, 3));

const svgNamespace = "http://www.w3.org/2000/svg";

export function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

export function icon(name) {
  const svg = document.createElementNS(svgNamespace, "svg");
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svgNamespace, "use");
  use.setAttribute("href", "#" + name);
  svg.append(use);
  return svg;
}

export function iconButton(name, label, action) {
  const button = element("button", "icon-button", icon(name));
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.addEventListener("click", action);
  return button;
}

export function utcDate(iso) {
  return new Date(iso + "T12:00:00Z");
}

export function shiftDate(iso, offset) {
  const date = utcDate(iso);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

export function mondayIndex(iso) {
  return (utcDate(iso).getUTCDay() + 6) % 7;
}

export async function api(path, options = {}) {
  const headers = { "X-Daycraft": document.body.dataset.account || "guest", ...options.headers };
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 && document.body.dataset.account) location.reload();
  if (response.status === 204) return null;
  if (!response.headers.get("Content-Type")?.includes("application/json")) {
    throw new Error("Daycraft could not complete the request. Try again.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Daycraft could not complete the request.");
  return data;
}

export function write(path, method, data) {
  return api(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export function saveWithImage(path, method, data, image) {
  if (!image) return write(path, method, data);
  if (image.size > 12 * 1024 ** 2) throw new Error("Choose an image up to 12 MiB.");
  const body = new FormData();
  body.append("data", JSON.stringify(data));
  body.append("image", image);
  return api(path, { method, body });
}

export function showError(id, message = "") {
  byId(id).textContent = message;
  byId(id).hidden = !message;
}
