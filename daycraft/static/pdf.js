import { weekdays } from "./ui.js";
import { hexColor } from "./colors.js";
import { blockRange, clockRange, timeLabel } from "./timetable.js";

// Draw in A4 landscape points at print resolution, independent of viewport,
// builder zoom, theme and scroll. Canvas uses the browser's text shaping.
const width = 841.89;
const height = 595.28;

function drawTitle(ctx, title, x, y, space) {
  const chars = Array.from(title.replace(/\s+/g, " "));
  if (space < ctx.measureText("…").width) return;
  for (let line = 0; chars.length && line < 4; line++) {
    let count = chars.length;
    while (count && ctx.measureText(chars.slice(0, count).join("")).width > space) count--;
    if (line === 3 && count < chars.length) {
      while (count && ctx.measureText(chars.slice(0, count).join("") + "…").width > space) count--;
      ctx.fillText(chars.slice(0, count).join("") + "…", x, y);
      return;
    }
    if (!count) return;
    const split = chars.lastIndexOf(" ", count);
    if (count < chars.length && split > 0) count = split;
    ctx.fillText(chars.splice(0, count).join(""), x, y);
    if (chars[0] === " ") chars.shift();
    y += 10;
  }
}

function drawSchedule({ start, end, blocks }) {
  const canvas = document.createElement("canvas");
  const scale = 300 / 72;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = "#191c21";
  ctx.font = "bold 21px sans-serif";
  ctx.fillText("Weekly schedule", 24, 39);
  ctx.textAlign = "right";
  ctx.font = "bold 10px sans-serif";
  ctx.fillText("DAYCRAFT   /   " + clockRange(start, end), width - 24, 38);
  const left = 94, right = width - 24, top = 76, row = 70;
  const x = (time) => left + (right - left) * (time - start) / (end - start);
  ctx.fillStyle = "#f3f5f6";
  ctx.fillRect(24, top - 19, right - 24, 19);
  ctx.fillRect(24, top, left - 24, row * 7);
  ctx.font = "bold 8px sans-serif";
  ctx.fillStyle = "#444952";
  ctx.fillText(timeLabel(end), right, top - 7);
  ctx.textAlign = "left";
  ctx.fillText(timeLabel(start), left, top - 7);
  ctx.textAlign = "center";
  const spacing = ctx.measureText("00:00").width + 3;
  let last = left + spacing / 2;
  for (let mark = Math.ceil((start + 1) / 60) * 60; mark < end; mark += 60) {
    ctx.fillStyle = "#e1e4e7";
    ctx.fillRect(x(mark), top, .45, row * 7);
    if (x(mark) - last < spacing || right - x(mark) < spacing * 1.5) continue;
    last = x(mark);
    ctx.fillStyle = "#444952";
    ctx.fillText(timeLabel(mark), last, top - 7);
  }
  ctx.textAlign = "left";
  ctx.lineWidth = .6;
  ctx.strokeStyle = "#d4d8dd";
  weekdays.forEach((name, index) => {
    const y = top + index * row;
    ctx.fillStyle = "#191c21";
    ctx.font = "bold 9px sans-serif";
    ctx.fillText(name, 30, y + row / 2 + 3);
    ctx.strokeRect(24, y, right - 24, row);
  });
  for (const block of blocks) {
    const y = top + block.day * row + 3;
    const startX = x(block.start);
    const w = x(block.start + block.duration) - startX;
    ctx.fillStyle = hexColor(block.color);
    ctx.globalAlpha = .35;
    ctx.fillRect(startX, y, w, row - 6);
    ctx.globalAlpha = 1;
    ctx.fillRect(startX, y, Math.min(w, 2), row - 6);
    ctx.fillStyle = "#17191c";
    ctx.font = "bold 8px sans-serif";
    drawTitle(ctx, block.title, startX + 4, y + 13, w - 6);
    ctx.font = "7px sans-serif";
    const time = blockRange(block);
    if (ctx.measureText(time).width <= w - 6) {
      ctx.fillText(time, startX + 4, y + 57);
    } else if (ctx.measureText("00:00").width <= w - 6) {
      ctx.fillText(timeLabel(block.start), startX + 4, y + 50);
      ctx.fillText(timeLabel(block.start + block.duration), startX + 4, y + 59);
    }
  }
  return canvas;
}

// A single JPEG image XObject on a single PDF page. Keep offsets byte-based
// and let the browser compress the image without sending schedule data away.
async function onePage(canvas) {
  const image = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", .97));
  const chunks = [];
  const offsets = [];
  let size = 0;
  function write(data) {
    chunks.push(data);
    size += typeof data === "string" ? data.length : data.size; // All PDF syntax here is ASCII.
  }
  function object(body, stream) {
    offsets.push(size);
    write(offsets.length + " 0 obj\n<< " + body);
    if (stream) {
      write(" /Length " + stream.size + " >>\nstream\n");
      write(stream);
      write("\nendstream");
    } else write(" >>");
    write("\nendobj\n");
  }
  write("%PDF-1.4\n");
  object("/Type /Catalog /Pages 2 0 R");
  object("/Type /Pages /Kids [3 0 R] /Count 1");
  object(`/Type /Page /Parent 2 0 R /MediaBox [0 0 ${width} ${height}] /Resources << /XObject << /Week 4 0 R >> >> /Contents 5 0 R`);
  if (!image) throw new Error("Image export failed");
  object(`/Type /XObject /Subtype /Image /Width ${canvas.width} /Height ${canvas.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode`, image);
  object("", new Blob([`q ${width} 0 0 ${height} 0 0 cm /Week Do Q`]));
  const start = size;
  write("xref\n0 6\n0000000000 65535 f \n");
  for (const offset of offsets) write(String(offset).padStart(10, "0") + " 00000 n \n");
  write("trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n" + start + "\n%%EOF\n");
  return new Blob(chunks, { type: "application/pdf" });
}

export async function downloadPdf(schedule, notify) {
  try {
    const pdf = await onePage(drawSchedule(schedule));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(pdf);
    link.download = "Daycraft-week.pdf";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch {
    notify("Could not create the PDF. Please try again.", true);
  }
}
