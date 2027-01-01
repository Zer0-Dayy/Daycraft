import { grip } from "./reorder.js";
import { api, byId, element as el, iconButton, saveWithImage, write } from "./ui.js";
import { setupSettings } from "./settings.js";

const states = { idea: "Idea", planned: "Planned", in_progress: "In progress", completed: "Completed" };
const badge = (p) => el("span", "state-badge " + p.state, states[p.state]);
const statuses = {
  not_started: "Not started",
  planned: "Planned",
  in_progress: "In progress",
  waiting: "Waiting",
  done: "Done",
  cancelled: "Cancelled",
  archived: "Archived",
};
const priorities = [
  ["", "No priority"],
  [2, "High"],
  [1, "Medium"],
  [0, "Low"],
];
function deadline(task, today) {
  if (!task.due) return "";
  if (active(task) && task.due < today) return "Overdue · " + task.due;
  return task.due === today ? "Due today" : "Due " + task.due;
}
const active = (t) => !t.trashed && !["done", "cancelled", "archived"].includes(t.status);
const label = (text, input) => el("label", "field", text, input);
const hint = (text) => el("p", "muted", text);
const actions = (...nodes) => el("div", "page-actions", ...nodes);
const pair = (...nodes) => el("div", "fields-inline", ...nodes);
function button(text, click, style = "secondary") {
  const node = el("button", "button " + style, text);
  node.type = "button";
  node.addEventListener("click", click);
  return node;
}
function input(value = "", required = false, type = "text") {
  const node = el(type === "textarea" ? "textarea" : "input");
  if (type !== "textarea") node.type = type;
  node.value = value ?? "";
  node.required = required;
  return node;
}
function select(options, value) {
  const node = el("select");
  for (const [id, text] of options) node.add(new Option(text, id));
  node.value = value ?? options[0]?.[0] ?? "";
  return node;
}
function check(checked, name, change) {
  const box = input("", false, "checkbox");
  box.checked = checked;
  box.setAttribute("aria-label", name);
  box.addEventListener("change", () => change(box.checked));
  return box;
}
const options = (rows) => rows.map((r) => [r.id, r.name]);

export function setupWorkspace({ notify, loadDashboard, progressLabel }) {
  let state,
    dashboard,
    pending = false,
    requestNumber = 0;
  let selectedArea = "",
    search = "",
    listFilter = "",
    showDone = false;
  const expandedTasks = new Set();
  const dialog = byId("workspace-dialog");
  const projectsView = byId("projects-view");
  const error = (e) => notify(e.message, true);
  const projectName = (id) => state?.projects.find((p) => p.id === id)?.name || "";
  const currentIds = () => dashboard.tasks.map((t) => t.id);
  const projectTasks = (id) => state.tasks.filter((t) => t.project_id === id && !t.trashed);

  function modal(title, contents, saveText, save) {
    const heading = el("h2", "", title);
    heading.id = "dialog-title";
    const submit = el("button", "button primary", saveText);
    const message = el("p", "form-error");
    message.hidden = true;
    const form = el(
      "form",
      "",
      el(
        "header",
        "dialog-heading",
        heading,
        iconButton("close", "Close", () => dialog.close()),
      ),
      ...contents,
      message,
      el(
        "footer",
        "dialog-actions",
        button("Cancel", () => dialog.close(), "quiet"),
        submit,
      ),
    );
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        await save();
        dialog.close();
        await refresh();
      } catch (e) {
        message.textContent = e.message;
        message.hidden = false;
        message.scrollIntoView({ block: "nearest" });
      } finally {
        submit.disabled = false;
      }
    });
    dialog.replaceChildren(form);
    dialog.showModal();
  }

  async function fetchState() {
    const n = ++requestNumber;
    const next = await api("/api/workspace");
    if (n === requestNumber) state = next;
  }
  async function enter() {
    try {
      await Promise.all([fetchState(), dashboard ? Promise.resolve() : loadDashboard()]);
      if (!state) return;
      if (location.hash === "#settings") renderTrash();
      else if (location.hash.startsWith("#projects")) renderProjects();
    } catch (e) {
      error(e);
    }
  }
  async function refresh() {
    const visible = location.hash.startsWith("#projects") || location.hash === "#settings";
    await Promise.all([loadDashboard(), visible ? enter() : Promise.resolve()]);
  }
  async function change(action, success) {
    if (pending) return;
    pending = true;
    for (const control of document.querySelectorAll(".task-row input,.task-row button"))
      control.disabled = true;
    try {
      await action();
      if (success) notify(success);
    } catch (e) {
      error(e);
    } finally {
      await refresh();
      pending = false;
      for (const control of document.querySelectorAll(".task-row input,.task-row button"))
        control.disabled = false;
      if (dashboard) renderToday(dashboard);
    }
  }
  function savePlan(ids, previous = currentIds(), day = dashboard.today) {
    return write("/api/plan", "PUT", { day, ids, previous });
  }
  function editArea(area) {
    const name = input(area?.name, true);
    const fields = [label("Area name", name)];
    if (area)
      fields.push(
        button(
          "Delete area",
          () => {
            if (confirm("Delete this area? Its projects will become uncategorized.")) {
              dialog.close();
              selectedArea = "";
              change(() => api("/api/areas/" + area.id, { method: "DELETE" }), "Area removed.");
            }
          },
          "quiet danger",
        ),
      );
    modal(area ? "Edit area" : "New area", fields, "Save area", () =>
      write(area ? "/api/areas/" + area.id : "/api/areas", area ? "PUT" : "POST", { name: name.value }),
    );
  }
  function editProject(project) {
    const name = input(project?.name, true);
    const area = select(
      [["", "Uncategorized"], ...options(state.areas)],
      project ? project.area_id : selectedArea === "none" ? "" : selectedArea,
    );
    const description = input(project?.description, false, "textarea");

    const cover = input("", false, "file");
    cover.accept = "image/png,image/jpeg,image/webp";
    const fields = [
      label("Project name", name),
      label("Area", area),
      label("Description", description),
      label("Cover picture", cover),
    ];
    const clear = input("", false, "checkbox");
    if (project?.picture) fields.push(el("label", "step-label", clear, "Remove current cover"));
    const savedId = project?.id;
    modal(project ? "Edit project" : "New project", fields, "Save project", async () => {
      const result = await saveWithImage(
        savedId ? "/api/projects/" + savedId : "/api/projects",
        savedId ? "PUT" : "POST",
        {
          name: name.value,

          description: description.value,
          area_id: Number(area.value) || null,
          clear_cover: clear.checked,
        },
        cover.files[0],
      );
      selectedArea = "";
      search = "";
      location.hash = "projects/" + result.id;
    });
  }
  function deleteProject(project) {
    const tasks = state.tasks.filter((t) => t.project_id === project.id);
    const steps = tasks.reduce((n, t) => n + t.steps.length, 0);
    if (
      !confirm(
        "Permanently delete “" +
          project.name +
          "”, its cover, " +
          tasks.length +
          " tasks (including " +
          tasks.filter((t) => t.trashed).length +
          " in Trash) and " +
          steps +
          " subtasks? This cannot be undone.",
      )
    )
      return;
    change(async () => {
      await api("/api/projects/" + project.id, { method: "DELETE" });
      location.hash = "projects";
    }, "Project deleted.");
  }
  function trash(task) {
    if (confirm("Move “" + task.title + "” and its subtasks to Trash?"))
      change(() => api("/api/tasks/" + task.id, { method: "DELETE" }), "Task moved to Trash.");
  }
  function renderTrash() {
    const rows = state.tasks
      .filter((t) => t.trashed)
      .map((task) => {
        const url = "/api/trash/" + task.id;
        return el(
          "div",
          "trash-row",
          el("strong", "", task.title),
          hint(projectName(task.project_id)),
          actions(
            button("Restore", () => change(() => api(url, { method: "POST" }), "Task restored.")),
            button(
              "Erase forever",
              () => {
                if (confirm("Permanently erase “" + task.title + "” and its subtasks?"))
                  change(() => api(url, { method: "DELETE" }), "Task erased.");
              },
              "quiet danger",
            ),
          ),
        );
      });
    byId("trash-list").replaceChildren(...(rows.length ? rows : [hint("Trash is empty.")]));
  }
  function editTask(projectId, task) {
    const name = input(task?.title, true);
    const project = select(options(state.projects), projectId);
    const status = select(Object.entries(statuses), task?.status);
    const priority = select(priorities, task?.priority);
    const due = input(task?.due, false, "date");
    const tags = input(task?.tags.join(", "));
    const note = input(task?.note, false, "textarea");
    const fields = el("div", "task-steps");
    function addStep(step) {
      const field = input(step?.title, true);
      field.placeholder = "Subtask name";
      field.setAttribute("aria-label", "Subtask name");
      const row = el(
        "div",
        "step-field",
        field,
        iconButton("up", "Move step up", () => {
          if (row.previousElementSibling) fields.insertBefore(row, row.previousElementSibling);
        }),
        iconButton("close", "Remove step", () => row.remove()),
      );
      row.read = () => ({ ...step, title: field.value });
      fields.append(row);
      if (!step) field.focus();
    }
    for (const step of task?.steps || []) addStep(step);
    const contents = [
      label("Task name", name),
      pair(label("Project", project), label("Status", status)),
      pair(label("Priority", priority), label("Due date", due)),
      label("Tags, separated by commas", tags),
      label("Notes", note),
      fields,
      button("+ Add subtask", () => addStep()),
    ];
    if (task?.completed_at) contents.push(hint("Completed " + task.completed_at.slice(0, 10)));
    if (task?.history.length) {
      const details = el("details", "", el("summary", "", task.history.length + " historical completions"));
      for (const item of task.history)
        details.append(
          hint(
            (item.skipped ? "Skipped · " : "") +
              (item.completed_at || item.original_due_date || "Date unavailable"),
          ),
        );
      contents.push(details);
    }
    modal(task ? "Edit task" : "New task", contents, "Save task", () =>
      write(task ? "/api/tasks/" + task.id : "/api/tasks", task ? "PUT" : "POST", {
        revision: task?.revision,
        project_id: Number(project.value),
        title: name.value,
        status: status.value,
        note: note.value,
        due: due.value,
        priority: priority.value === "" ? null : Number(priority.value),
        tags: tags.value
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        steps: Array.from(fields.children, (row) => row.read()),
      }),
    );
  }
  function toggle(task, checked, step) {
    const updated = { ...task, day: dashboard?.today || state.today };
    if (step) {
      updated.steps = task.steps.map((s) => (s.id === step.id ? { ...s, done: checked } : s));
    } else updated.status = checked ? "done" : "not_started";
    change(() => write("/api/tasks/" + task.id, "PUT", updated));
  }
  function moveToday(task, delta) {
    const ids = currentIds();
    const index = ids.indexOf(task.id);
    if (index < 0 || !ids[index + delta]) return;
    ids.splice(index, 1);
    ids.splice(index + delta, 0, task.id);
    change(() => savePlan(ids));
  }
  const drafts = new Map();
  function quickEntry(project) {
    const field = input(drafts.get(project.id) || "", false, "textarea");
    field.rows = 1;
    field.placeholder = "New task · type or paste a list";
    field.setAttribute("aria-label", "New task");
    const add = button("Add", submit, "primary");
    const feedback = el("div", "quick-feedback");
    feedback.setAttribute("role", "status");
    const lines = () =>
      field.value
        .split(/\r?\n/)
        .map((t) => t.trim())
        .filter(Boolean);
    field.oninput = () => {
      drafts.set(project.id, field.value);
      const count = lines().length;
      field.rows = Math.min(6, field.value.split("\n").length);
      add.textContent = count > 1 ? "Add " + count + " tasks" : "Add";
      add.disabled = !count;
      feedback.replaceChildren();
    };
    field.oninput();
    field.onkeydown = (e) => {
      if (e.isComposing || field.readOnly) return;
      if (e.key === "Escape") {
        field.value = "";
        field.oninput();
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    };
    async function submit() {
      if (add.disabled || field.readOnly) return;
      field.readOnly = add.disabled = true;
      try {
        const titles = lines();
        const { ids } = await write("/api/projects/" + project.id + "/tasks/batch", "POST", { titles });
        drafts.delete(project.id);
        if (location.hash !== "#projects/" + project.id) return;
        listFilter = "";
        await enter();
        const next = byId("quick-task");
        if (!next) return;
        const editor = next.querySelector("textarea");
        editor.value = "";
        editor.oninput();
        editor.focus({ preventScroll: true });
        next.querySelector(".quick-feedback").append(
          ids.length === 1 ? "Task added" : "Added " + ids.length + " tasks",
          button(
            "View",
            () => projectsView.querySelector('[data-sort-id="' + ids[0] + '"] .grip')?.focus(),
            "quiet",
          ),
        );
      } catch (e) {
        field.readOnly = add.disabled = false;
        feedback.textContent = e.message;
        field.focus();
      }
    }
    const block = el("div", "quick-task", el("div", "quick-line", field, add), feedback);
    block.id = "quick-task";
    return block;
  }
  function taskRow(task, home = false) {
    const box = check(task.status === "done", task.title, (on) => toggle(task, on));
    box.className = "habit-checkbox";
    const count = task.steps.filter((s) => s.done).length;
    box.indeterminate = count > 0 && count < task.steps.length && task.status !== "done";
    const meta = [
      home && task.project,
      task.carried && "Carried over",
      !home && task.status !== "not_started" && statuses[task.status],
      deadline(task, home ? dashboard.today : state.today),
      task.priority != null && ["Low", "Medium", "High"][task.priority],
      task.steps.length && count + "/" + task.steps.length + " steps",
      ...task.tags.map((t) => "#" + t),
    ]
      .filter(Boolean)
      .join(" · ");
    const controls = el("div", "row-tools");
    if (task.assigned)
      controls.append(
        iconButton("close", "Remove from Today", () =>
          change(() => savePlan(currentIds().filter((id) => id !== task.id)), "Removed from Today."),
        ),
      );
    else if (active(task))
      controls.append(
        iconButton("plus", "Add to Today", () =>
          change(() => savePlan([...currentIds(), task.id]), "Added to Today."),
        ),
      );
    if (home)
      controls.append(
        iconButton("up", "Move up", () => moveToday(task, -1)),
        iconButton("down", "Move down", () => moveToday(task, 1)),
      );
    else if (active(task) && task.status !== "in_progress") {
      const start = button(
        "▷",
        () => change(() => write("/api/tasks/" + task.id, "PUT", { ...task, status: "in_progress" })),
        "quiet start",
      );
      start.title = "Start task";
      start.setAttribute("aria-label", start.title);
      controls.append(start);
    }
    controls.append(
      iconButton("pencil", "Edit task", async () => {
        try {
          if (home) await fetchState();
          editTask(task.project_id, task);
        } catch (e) {
          error(e);
        }
      }),
      iconButton("delete", "Delete task", () => trash(task)),
    );
    const row = el(
      "article",
      "task-row",
      el(
        "div",
        "task-line",
        el(
          "div",
          "task-copy",
          el("label", "habit-label", box, el("strong", "", task.title)),
          el("span", "habit-meta", meta),
        ),
        controls,
      ),
    );
    if (!home) {
      const line = row.querySelector(".task-line");
      const more = button(
        "•••",
        () => {
          const shown = line.classList.toggle("show-tools");
          more.setAttribute("aria-expanded", shown);
        },
        "quiet more",
      );
      more.setAttribute("aria-label", "Actions for " + task.title);
      more.setAttribute("aria-expanded", "false");
      line.append(more);
      grip(
        row,
        task.id,
        task.title,
        () => projectTasks(task.project_id).map((t) => t.id),
        (data) => change(() => write("/api/projects/" + task.project_id + "/order", "PUT", data)),
      );
    }
    if (task.steps.length) {
      const steps = el("div", "checklist-steps");
      for (const step of task.steps)
        steps.append(
          el(
            "label",
            "step-label",
            check(step.done, step.title, (on) => toggle(task, on, step)),
            el("span", "", step.title),
          ),
        );
      if (home) row.append(steps);
      else {
        const group = el(
          "details",
          "",
          el("summary", "", "Subtasks · " + count + "/" + task.steps.length),
          steps,
        );
        group.open = expandedTasks.has(task.id);
        group.addEventListener("toggle", () => {
          if (group.open) expandedTasks.add(task.id);
          else expandedTasks.delete(task.id);
        });
        row.append(group);
      }
    }
    return row;
  }
  function renderToday(data) {
    dashboard = data;
    byId("task-count").textContent = data.tasks.length ? progressLabel(data.task_progress[data.today]) : "";
    byId("daily-tasks").replaceChildren(
      ...(data.tasks.length
        ? data.tasks.map((t) => taskRow(t, true))
        : [el("p", "empty", "Choose project tasks with Plan My Day.")]),
    );
  }

  function renderProjects() {
    const current = state.projects.find((p) => location.hash === "#projects/" + p.id);
    if (current) return renderDetail(current);
    listFilter = "";
    const query = input(search, false, "search");
    query.placeholder = "Search projects or tasks";
    query.setAttribute("aria-label", query.placeholder);
    const filters = el("div", "area-tabs");
    const grid = el("div", "project-grid");
    function redraw() {
      const tabs = [["", "All projects"], ...options(state.areas), ["none", "Uncategorized"]];
      filters.replaceChildren(
        ...tabs.map(([id, name]) => {
          const tab = button(
            name,
            () => {
              selectedArea = String(id);
              redraw();
            },
            "quiet",
          );
          tab.setAttribute("aria-pressed", String(id) === selectedArea);
          if (typeof id !== "number") return tab;
          const wrapper = el("div", "area-tab", tab);
          grip(
            wrapper,
            id,
            name,
            () => state.areas.map((a) => a.id),
            (data) => change(() => write("/api/areas/order", "PUT", data)),
            true,
          );
          return wrapper;
        }),
      );
      const area = state.areas.find((a) => String(a.id) === selectedArea);
      if (area) filters.append(iconButton("pencil", "Edit area", () => editArea(area)));
      const term = search.trim().toLowerCase();
      const cards = [];
      for (const p of state.projects) {
        if (selectedArea && selectedArea !== String(p.area_id ?? "none")) continue;
        const tasks = projectTasks(p.id);
        if (term && !p.name.toLowerCase().includes(term) && !tasks.some((t) => matches(t, term))) continue;
        const done = p.done;
        const progress = el("progress");
        progress.max = p.total || 1;
        progress.value = done;
        progress.setAttribute("aria-label", "Project progress");
        const cover = el("div", "cover color-" + (p.id % 5), p.name.slice(0, 1).toUpperCase());
        if (p.picture) {
          const image = el("img");
          image.loading = "lazy";
          image.src = "/api/projects/" + p.id + "/cover";
          image.alt = "";
          cover.replaceChildren(image);
        }
        const title = state.areas.find((a) => a.id === p.area_id)?.name || "Uncategorized";
        const link = el(
          "a",
          "panel project-card",
          cover,
          el(
            "div",
            "card-content",
            el("div", "eyebrow", title),
            el("h2", "", p.name),
            progress,
            el("div", "card-meta", badge(p), el("span", "", done + " / " + p.total + " done")),
          ),
        );
        link.href = "#projects/" + p.id;
        link.addEventListener("click", () => {
          listFilter = term && !p.name.toLowerCase().includes(term) ? search : "";
          if (listFilter) showDone = true;
        });
        cards.push(link);
      }
      grid.replaceChildren(
        ...(cards.length
          ? cards
          : [
              el(
                "div",
                "panel blank",
                el("h2", "", state.projects.length ? "No matching projects" : "Create your first project"),
                hint("Group projects into areas, then pick tasks for your day."),
                button("New project", () => editProject(), "primary"),
              ),
            ]),
      );
    }
    query.oninput = () => {
      search = query.value;
      redraw();
    };
    projectsView.replaceChildren(
      el(
        "header",
        "page-heading",
        el("h1", "", "Projects"),
        actions(
          button("New area", () => editArea()),
          button("+ New project", () => editProject(), "primary"),
        ),
      ),
      el("div", "project-tools", filters, query),
      grid,
    );
    redraw();
  }
  function matches(t, term) {
    return [t.title, t.note, ...t.tags, ...t.steps.map((s) => s.title)]
      .join(" ")
      .toLowerCase()
      .includes(term);
  }
  function renderDetail(project) {
    const back = el("a", "back-link", "← All projects");
    back.href = "#projects";
    const tasks = projectTasks(project.id);
    const heading = el(
      "header",
      "page-heading",
      el("div", "", back, el("h1", "", project.name)),
      actions(button("Edit project", () => editProject(project))),
    );
    const query = input(listFilter, false, "search");
    query.placeholder = "Search tasks or tags";
    query.setAttribute("aria-label", query.placeholder);
    const list = el("div", "checklist-items");
    const allDone = tasks.length && tasks.every((t) => t.status === "done");
    function redraw() {
      const results = tasks.filter(
        (t) => (showDone || t.status !== "done") && matches(t, listFilter.toLowerCase()),
      );
      list.replaceChildren(
        ...(results.length
          ? results.map((t) => taskRow(t))
          : [
              el(
                "p",
                "empty",
                allDone && !showDone
                  ? "All tasks complete. Select Show completed to review them."
                  : tasks.length
                    ? "No matching tasks."
                    : "Add a task to start planning.",
              ),
            ]),
      );
    }
    query.oninput = () => {
      listFilter = query.value;
      redraw();
    };
    const toggle = check(showDone, "Show completed", (checked) => {
      showDone = checked;
      redraw();
    });
    const area = state.areas.find((a) => a.id === project.area_id);
    const info = el(
      "div",
      "project-summary",
      el(
        "div",
        "",
        el("h2", "", area?.name || "Uncategorized"),
        el("div", "project-count", badge(project), hint(project.done + " of " + project.total + " done")),
        hint(project.description),
      ),
    );
    if (project.picture) {
      const image = el("img");
      image.src = "/api/projects/" + project.id + "/cover";
      image.alt = "";
      info.prepend(image);
    }
    projectsView.replaceChildren(
      heading,
      info,
      el(
        "section",
        "panel",
        el(
          "header",
          "panel-heading",
          el("h2", "", "Tasks · " + project.total),
          query,
          el("label", "step-label", toggle, "Show completed"),
        ),
        quickEntry(project),
        list,
      ),
      button("Delete project", () => deleteProject(project), "quiet danger"),
    );
    redraw();
  }
  byId("plan-day").addEventListener("click", async () => {
    try {
      await Promise.all([fetchState(), loadDashboard()]);
      if (!dashboard) throw new Error("The planner is still loading.");
      if (!state.projects.length) {
        location.hash = "projects";
        editProject();
        return;
      }
      const previous = currentIds(),
        day = dashboard.today;
      const chosen = new Set(previous);
      const query = input("", false, "search");
      query.placeholder = "Search tasks, notes or tags";
      query.setAttribute("aria-label", query.placeholder);
      const area = select([["", "All areas"], ...options(state.areas)]);
      const project = select([["", "All projects"], ...options(state.projects)]);
      const projectsById = new Map(state.projects.map((p) => [p.id, p]));
      const priority = select([["all", "Any priority"], ...priorities]);
      const due = select([
        ["", "Any date"],
        ["due", "Due or overdue"],
        ["future", "Upcoming"],
        ["none", "No deadline"],
      ]);
      const tag = select([
        ["", "All tags"],
        ...Array.from(new Set(state.tasks.flatMap((t) => t.tags)))
          .sort()
          .map((t) => [t, t]),
      ]);
      const list = el("div", "pick-list");
      const count = hint("");
      const update = () => {
        count.textContent = chosen.size + " selected for today";
      };
      const tasks = state.tasks
        .filter((t) => active(t) || t.assigned)
        .sort((a, b) => (a.due || "9999").localeCompare(b.due || "9999"));
      function redraw() {
        const rows = [];
        for (const t of tasks) {
          const p = projectsById.get(t.project_id);
          if (
            (area.value && p.area_id !== Number(area.value)) ||
            (project.value && t.project_id !== Number(project.value)) ||
            (priority.value !== "all" && String(t.priority ?? "") !== priority.value) ||
            (due.value === "due" && !(t.due && t.due <= day)) ||
            (due.value === "future" && !(t.due > day)) ||
            (due.value === "none" && t.due) ||
            (tag.value && !t.tags.includes(tag.value)) ||
            !matches(t, query.value.toLowerCase())
          )
            continue;
          const box = check(chosen.has(t.id), t.title, (on) => {
            if (on) chosen.add(t.id);
            else chosen.delete(t.id);
            update();
          });
          const details = [
            deadline(t, day),
            p.name,
            t.priority != null && ["Low", "Medium", "High"][t.priority],
            t.status === "done" && "Done",
          ].filter(Boolean);
          rows.push(
            el(
              "label",
              "pick-row",
              box,
              el(
                "span",
                "",
                t.title,
                el(
                  "small",
                  active(t) && t.due && t.due < day ? "habit-meta overdue" : "habit-meta",
                  details.join(" · "),
                ),
              ),
            ),
          );
        }
        list.replaceChildren(...(rows.length ? rows : [hint("No matching tasks.")]));
        update();
      }
      area.oninput = () => {
        const available = state.projects.filter((p) => !area.value || p.area_id === Number(area.value));
        project.replaceChildren(
          new Option("All projects", ""),
          ...available.map((p) => new Option(p.name, p.id)),
        );
        redraw();
      };
      for (const field of [query, project, priority, due, tag]) field.oninput = redraw;
      redraw();
      modal(
        "Plan My Day",
        [
          query,
          pair(label("Area", area), label("Project", project)),
          pair(label("Priority", priority), label("Deadline", due)),
          label("Tag", tag),
          count,
          list,
        ],
        "Save plan",
        () => savePlan([...chosen], previous, day),
      );
    } catch (e) {
      error(e);
    }
  });
  setupSettings(notify, refresh);
  return { enter, renderToday };
}
