import { setupTransfer } from "./transfer.js";
import { api, byId, element, saveWithImage, write } from "./ui.js";

export function setupSettings(notify, refresh) {
  const on = (id, callback) => {
    const control = byId(id);
    if (!control) return;
    control.addEventListener(control.tagName === "FORM" ? "submit" : "click", async (event) => {
      event.preventDefault();
      const button = event.submitter || control;
      button.disabled = true;
      try {
        await callback();
      } catch (e) {
        notify(e.message, true);
      } finally {
        button.disabled = false;
      }
    });
  };
  setupTransfer(on,notify);
  for (const zone of Intl.supportedValuesOf?.("timeZone") || []) byId("zones").append(new Option(zone, zone));
  on("logout", async () => {
    await write("/api/logout", "POST", {});
    location.replace("/");
  });
  on("profile", async () => {
    const file = byId("avatar-file").files[0];
    await saveWithImage("/api/profile", "PUT", Object.fromEntries(new FormData(byId("profile"))), file);
    location.reload();
  });
  on("clear-avatar", async () => {
    await api("/api/avatar", { method: "DELETE" });
    location.reload();
  });
  on("invite", async () => {
    const result = await write("/api/invite", "POST", {});
    const link = byId("invite-link");
    link.value = location.origin + "/#invite=" + result.code;
    link.hidden = false;
    link.select();
  });

  let key;
  const picker = byId("archive-files");
  const preview = byId("preview-import");
  const confirm = byId("confirm-import");
  const photo = byId("import-photo");
  const summary = byId("import-summary");
  const labels = {
    areas: "Areas",
    projects: "Projects",
    covers: "Project covers",
    tasks: "Main tasks",
    subtasks: "Subtasks",
    completed: "Completed records",
    converted_recurring: "Converted to ordinary tasks",
    orphan_steps: "Subtasks recovered",
    recovery_groups: "Groups in Imported Tasks",
    linked_history: "Historical completions",
    unmatched_history: "Unmatched history",
    missing_dates: "Missing completion dates",
    inconsistent_groups: "Checklists with status differences",
    missing_covers: "Missing covers",
    skipped_existing: "Already present",
    inbox_skipped: "Inbox items skipped",
  };
  function reset() {
    summary.replaceChildren();
    confirm.hidden = photo.hidden = true;
    photo.querySelector("input").checked = false;
    key = null;
  }
  picker.addEventListener("change", reset);
  async function run(action) {
    if (!picker.files.length) throw new Error("Choose your backup first.");
    const data = new FormData();
    for (const file of picker.files) data.append("files", file);
    if (key) data.append("key", key);
    const usePhoto = photo.querySelector("input").checked;
    if (usePhoto) data.append("avatar", "yes");
    picker.disabled = preview.disabled = confirm.disabled = true;
    summary.textContent = action === "preview" ? "Checking your backup…" : "Importing projects…";
    try {
      const result = await api("/api/import/" + action, { method: "POST", body: data });
      const done = action === "confirm" || result.duplicate;
      const heading = result.duplicate
        ? "Already imported · original report"
        : done
          ? "Import complete"
          : "Import preview";
      const list = element("dl", "report");
      for (const [field, label] of Object.entries(labels)) {
        if (result.report[field] || ["areas", "projects", "tasks", "subtasks"].includes(field))
          list.append(element("dt", "", label), element("dd", "", String(result.report[field])));
      }
      summary.replaceChildren(element("strong", "", heading), list);
      confirm.hidden = done;
      photo.hidden = done || !result.report.avatar_available;
      key = result.key;
      if (done) {
        const link = element("a", "button secondary", "View projects");
        link.href = "#projects";
        summary.append(link);
        if (usePhoto && !result.duplicate) {
          for (const node of document.querySelectorAll(".avatar")) {
            const image = element("img", "avatar");
            image.src = "/api/avatar";
            image.alt = "";
            node.replaceWith(image);
          }
        }
        await refresh();
      }
    } catch (error) {
      reset();
      summary.textContent = error.message;
    } finally {
      picker.disabled = preview.disabled = confirm.disabled = false;
    }
  }
  on("preview-import", () => {
    reset();
    return run("preview");
  });
  on("confirm-import", () => run("confirm"));
}
