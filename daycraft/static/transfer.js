import { api, byId, element as el, write } from "./ui.js";
const prefix = "/api/sync/v1/";
const post = (url, body = {}) => write(url, "POST", body);
const when = (date) => (date ? new Date(date).toLocaleString() : "Never");
function reload(message) {
  alert(message);
  location.reload();
}
function safeToReplace() {
  if (byId("draft-status").textContent) throw Error("Save or discard your schedule draft first.");
}
export function setupTransfer(on, notify) {
  const password = byId("backup-password"),
    file = byId("backup-file"),
    scope = byId("backup-scope");
  const summary = byId("backup-summary"),
    restore = byId("backup-restore");
  let preview;
  function reset() {
    preview = null;
    restore.hidden = summary.hidden = true;
  }
  file.onchange = password.oninput = reset;
  if (scope)
    scope.onchange = () => {
      byId("password-help").textContent =
        scope.value === "server"
          ? "Encryption is required. This ZIP contains all planners and password hashes."
          : "Use at least 10 characters to encrypt your ZIP. Keep the password safe.";
      password.placeholder =
        scope.value === "server" ? "Required · at least 10 characters" : "Optional for personal backups";
    };
  on("backup-export", async () => {
    const response = await fetch("/api/backups/export", {
      method: "POST",
      headers: { "X-Daycraft": document.body.dataset.account, "Content-Type": "application/json" },
      body: JSON.stringify({ password: password.value, scope: scope?.value || "personal" }),
    });
    if (!response.ok) throw Error((await response.json()).error);
    const link = el("a");
    link.download =
      response.headers.get("Content-Disposition")?.match(/Daycraft-Backup-\d{4}-\d\d-\d\d\.zip/)?.[0] ||
      "Daycraft-Backup.zip";
    link.href = URL.createObjectURL(await response.blob());
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    password.value = "";
    reset();
  });
  function upload(action) {
    if (!file.files.length) throw Error("Choose a Daycraft ZIP first.");
    const data = new FormData();
    data.append("backup", file.files[0]);
    data.append("password", password.value);
    if (preview) data.append("key", preview.key);
    return api("/api/backups/" + action, { method: "POST", body: data });
  }
  on("backup-preview", async () => {
    reset();
    preview = await upload("preview");
    const c = preview.counts;
    summary.replaceChildren(
      el(
        "strong",
        "",
        preview.scope === "server" ? "Entire server · " + preview.users + " accounts" : "Your planner",
      ),
      el("p", "muted", "Daycraft " + preview.version + " · " + when(preview.date)),
      el(
        "p",
        "",
        c.area +
          " areas · " +
          c.project +
          " projects · " +
          c.task +
          " tasks · " +
          c.habit +
          " habits · " +
          c.check +
          " check-ins",
      ),
      el(
        "p",
        "muted",
        "Restore replaces current data and disconnects paired devices. A recovery snapshot will be saved first.",
      ),
    );
    restore.hidden = summary.hidden = false;
  });
  on("backup-restore", async () => {
    safeToReplace();
    if (
      !confirm(
        preview.scope === "server"
          ? "Replace ALL accounts and sign everyone out?"
          : "Replace your planner with this backup?",
      )
    )
      return;
    const result = await upload("restore");
    reload("Restore complete. Recovery folder: " + result.recovery);
  });

  async function status() {
    if (location.hash !== "#settings") return;
    if (byId("device-list")) {
      const result = await api(prefix + "devices");
      const list = byId("device-list");
      list.replaceChildren();
      for (const device of result.devices) {
        const revoke = el("button", "button danger quiet", "Revoke access");
        revoke.onclick = async () => {
          if (!confirm("Disconnect this device? Its offline copy will remain on the device.")) return;
          try {
            await api(prefix + "devices/" + device.id, { method: "DELETE" });
            await status();
          } catch (e) {
            notify(e.message, true);
          }
        };
        list.append(
          el(
            "div",
            "",
            el("strong", "", device.name + " · " + device.id.slice(0, 6)),
            el("p", "muted", "Last sync · " + when(device.last_sync)),
            revoke,
          ),
        );
      }
      if (!result.devices.length) list.append(el("p", "muted", "No devices paired."));
    } else {
      const info = await api("/api/companion");
      byId("pair-fields").hidden = info.paired;
      byId("disconnect-device").hidden = byId("sync-now").hidden = !info.paired;
      byId("server-address").readOnly = info.paired;
      if (info.address) byId("server-address").value = info.address;
      byId("sync-state").textContent = info.paired
        ? "Last sync · " + when(info.last) + " · " + info.pending + " pending records"
        : "Offline · no server paired";
    }
  }
  const refresh = () => status().catch((e) => notify(e.message, true));
  window.addEventListener("hashchange", refresh);
  refresh();
  on("create-code", async () => {
    const field = byId("pairing-code");
    field.value = (await post(prefix + "code")).code;
    field.hidden = false;
    field.select();
    setTimeout(() => {
      field.hidden = true;
      field.value = "";
    }, 300000);
    await status();
  });
  on("pair-device", async () => {
    const address = byId("server-address").value.trim();
    if (
      !/^https:\/\//i.test(address) &&
      !confirm(
        "HTTP exposes your planner and device token to network observers. Continue only on a trusted private network?",
      )
    )
      return;
    const result = await post("/api/companion/pair", {
      address,
      code: byId("device-code").value,
      trusted: true,
    });
    byId("device-code").value = "";
    notify("Paired with " + result.username + ". Choose Sync now to preview.");
    await status();
  });
  on("disconnect-device", async () => {
    if (!confirm("Keep your offline planner and disconnect? Revoke this device in the server settings too."))
      return;
    await post("/api/companion/disconnect");
    location.reload();
  });
  const panel = byId("sync-summary");
  async function sync(body) {
    safeToReplace();
    const state = byId("sync-state");
    state.textContent = "Checking changes…";
    panel.hidden = true;
    byId("disconnect-device").disabled = true;
    try {
      const result = await post("/api/companion/sync", body);
      if (result.ok) {
        if (result.download)
          reload("Sync complete. Sent " + result.upload + " records and received " + result.download + ".");
        else {
          notify(result.upload ? "Sync complete." : "Already up to date.");
          await status();
        }
        return;
      }
      state.textContent = result.first ? "First sync · Review changes" : "Resolve conflicting changes";
      panel.replaceChildren(
        el(
          "p",
          "",
          result.upload +
            " local and " +
            result.download +
            " server records to compare. Independent changes will be merged.",
        ),
      );
      result.planners?.forEach((p, i) => {
        panel.append(
          el(
            "div",
            "",
            el("strong", "", (i ? "Server" : "Laptop") + " · " + p.name),
            el("p", "muted", p.projects + " projects · " + p.tasks + " tasks · " + p.habits + " habits"),
          ),
        );
      });
      const choices = { ...body.choices };
      const selects = [];
      for (const item of result.conflicts) {
        const select = el("select");
        select.append(
          new Option("Choose a version", ""),
          new Option("Keep laptop", "local"),
          new Option("Keep server", "remote"),
        );
        if (item.duplicate) select.append(new Option("Keep both", "both"));
        selects.push([item.id, select]);
        panel.append(
          el(
            "div",
            "transfer-list",
            el("strong", "", item.label),
            el("details", "", el("summary", "", "Laptop"), el("pre", "", item.local)),
            el("details", "", el("summary", "", "Server"), el("pre", "", item.remote)),
            select,
          ),
        );
      }
      const apply = el("button", "button primary", "Confirm sync");
      apply.onclick = async () => {
        for (const [id, select] of selects) {
          if (!select.value) {
            select.focus();
            return;
          }
          choices[id] = select.value;
        }
        apply.disabled = byId("sync-now").disabled = true;
        try {
          await sync({ key: result.key, choices });
        } catch (e) {
          notify(e.message, true);
        } finally {
          apply.disabled = byId("sync-now").disabled = false;
        }
      };
      panel.append(apply);
      panel.hidden = false;
    } catch (e) {
      state.textContent = e.message;
      throw e;
    } finally {
      byId("disconnect-device").disabled = false;
    }
  }
  on("sync-now", () => sync({}));
}
