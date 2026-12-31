import { byId, element, showError } from "./ui.js";

const colors = new Map();
for (const swatch of document.querySelectorAll("#presets .swatch")) {
  const { color, hex } = swatch.dataset;
  colors.set(color, hex);
  swatch.style.setProperty("--block-color", hex);
}

export function hexColor(color) {
  return colors.get(color) ?? color;
}

export function setupPalette(form, update) {
  const custom = byId("custom-swatches");
  const picker = byId("picker");
  const hex = byId("hex");
  const remove = byId("remove-color");
  let palette = [];
  let initial;

  function select(value) {
    remove.hidden = !palette.includes(value);
    picker.value = hex.value = hexColor(value);
  }

  function render(swatches, selected) {
    palette = swatches;
    custom.replaceChildren();
    const choices = new Set(palette);
    if (selected.startsWith("#")) choices.add(selected);
    for (const color of choices) {
      const radio = element("input");
      radio.type = "radio";
      radio.name = "color";
      radio.value = color;
      radio.setAttribute("aria-label", color);
      const label = element("label", "swatch", radio, element("span"));
      label.title = color;
      label.style.setProperty("--block-color", color);
      custom.append(label);
    }
    form.elements.color.value = selected;
    select(selected);
  }

  form.addEventListener("change", (event) => {
    if (event.target.name === "color") select(event.target.value);
  });
  picker.addEventListener("input", () => { hex.value = picker.value; });
  function readHex() {
    const match = /^#?([0-9a-f]{6})$/i.exec(hex.value.trim());
    return match && "#" + match[1].toLowerCase();
  }
  hex.addEventListener("input", () => {
    if (readHex()) picker.value = readHex();
  });
  function add() {
    const color = readHex();
    if (!color) return showError("block-error", "Enter a six-digit color such as #34abcd.");
    const swatches = [...new Set([...palette, color])];
    if (swatches.length !== palette.length) update(swatches);
    render(swatches, color);
    showError("block-error");
  }
  byId("add-color").addEventListener("click", add);
  hex.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      add();
    }
  });
  remove.addEventListener("click", () => {
    const color = form.elements.color.value;
    const remaining = palette.filter((value) => value !== color);
    update(remaining);
    render(remaining, initial);
  });
  return (swatches, selected) => {
    initial = selected;
    render(swatches, selected);
  };
}
