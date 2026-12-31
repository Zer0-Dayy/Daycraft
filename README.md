# Daycraft

Daycraft is a self-hosted weekly timetable and daily habit tracker for CasaOS. It runs in a single Docker container on AMD64 or ARM64.

## Install on CasaOS

1. Free host port **3003** if it is in use.
2. Open **Custom Install → Import** and paste the contents of [compose.yaml](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/v2.2.0/compose.yaml).
3. Check that **Volumes** maps `/DATA/AppData/daycraft-v2` on the host to `/data` in the container. Install and open the **Daycraft** tile or visit `http://YOUR_CASAOS_IP:3003`.

If port **3003** is unavailable, set the host port and the Web UI port to **8080**. In Compose these settings are `published` and `port_map`. Daycraft listens on port `3003` inside the container.

### Update an existing CasaOS install

From **v2.0.0 or v2.1.0**, open **Daycraft → Settings**, change only **Tag** to `v2.2.0`, and save. Reuse the current host folder mapped to `/data` to keep your schedule, habits, and Flow State.

For a clean start from an older install, update the existing Daycraft tile in **Settings** with these fields.

| Field | Value |
| --- | --- |
| Docker Image | `ghcr.io/zer0-dayy/daycraft` |
| Tag | `v2.2.0` |
| Volume host path | `/DATA/AppData/daycraft-v2` |
| Volume container path | `/data` |
| Icon URL | [Version 2 icon](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/v2.0.0/daycraft/static/icon.png) |

Keep the existing port mapping and save. The old database remains in its original folder, so changing back to the old image and mount restores the previous install. If you want to continue an existing habit database, back it up and use its original mount with the new image. Past task entries stay in the database, and the checklist and Flow State use habit records. [Version 1 backup and recovery steps](https://github.com/Zer0-Dayy/Daycraft/blob/v1.0.2/README.md#update-an-existing-casaos-install)

### Docker Compose

```bash
git clone --branch v2.2.0 https://github.com/Zer0-Dayy/Daycraft.git
cd Daycraft
docker compose up -d
```

## Use Daycraft

- **Home** shows this week from Monday to Sunday, with today highlighted. On desktop the whole time range fits across the timetable. On phones you can scroll sideways to see more hours. Select a block to read its exact start, end, and duration. **Now** and **Next** show your current activity, free time and upcoming plans in the tracker timezone.
- **Schedule Builder** edits one repeating timetable for classes, study, workouts, and other plans. Adjust the daily hours and use **Zoom** for more editing room. Drag to move, drag an edge to resize, or hold the right mouse button and drag to duplicate. On touch screens, tap a block and choose **Duplicate**. Press Escape to cancel a drag. Overlaps trim or split earlier blocks. Confirm before replacing any fully covered blocks. Use **Undo** / **Redo** (Ctrl+Z / Ctrl+Y or Cmd+Z / Cmd+Shift+Z) for up to 50 changes in the draft. **Save schedule** publishes the draft to Home.
- **Colors** includes 24 presets. In the block editor, pick a color or enter a six-digit hex value, then choose **Add color**. Select a saved swatch and choose **Remove** to forget it without recoloring existing blocks. Swatch changes join the draft and sync across devices on **Save schedule**.
- **Download PDF** exports the saved week from Home or the draft from Builder. Your browser creates one A4 landscape page locally. Narrow blocks use abbreviated labels or color alone.
- **Habits** manages recurring checklists and reusable subtasks. Check off today’s habits on Home. Completions are editable until midnight in the tracker’s timezone.
- **Flow State** counts each subtask and each standalone habit once. White means nothing due, gray means 0%, and green intensity follows the day's fraction complete. The percentage above the calendar covers all due units over the last 365 days. Select any date to see its fraction and percentage.
- **Perfect Days** glow at 100%. The completion animation respects reduced motion. Streaks count consecutive perfect scheduled days within the last 365 days. Days off are skipped, and today can only break the streak after midnight. Existing history is recalculated from your recorded checklists.

## Data and configuration

Daycraft uses one shared tracker without login, intended for a private home network. On a new CasaOS install, SQLite stores schedules, habits, and completion history in `/DATA/AppData/daycraft-v2/daycraft.sqlite3`. Keep the same host data folder when restarting, updating, or replacing the container.

Set `DAYCRAFT_TZ` to your IANA timezone in Compose or CasaOS. The default is `Africa/Tunis`. It determines the current week and today’s highlight on Home, along with the midnight lock for habit completions. Back up Daycraft by stopping the container and copying its data directory.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests
node --test tests/*.test.mjs  # Node.js 22.7+
flask --app daycraft run --port 3003
```

GitHub Actions runs the checks and publishes images to GitHub Container Registry for version tags.
