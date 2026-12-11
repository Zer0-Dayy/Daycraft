# Daycraft

Daycraft is a self-hosted weekly timetable and daily habit tracker for CasaOS. It runs in a single Docker container on AMD64 or ARM64.

## Install on CasaOS

1. Free host port **3003** if it is in use.
2. Open **Custom Install → Import** and paste the contents of [compose.yaml](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/v2.1.0/compose.yaml).
3. Check that **Volumes** maps `/DATA/AppData/daycraft-v2` on the host to `/data` in the container. Install and open the **Daycraft** tile or visit `http://YOUR_CASAOS_IP:3003`.

If port **3003** is unavailable, set the host port and the Web UI port to **8080**. In Compose these settings are `published` and `port_map`. Daycraft listens on port `3003` inside the container.

### Update an existing CasaOS install

From **v2.0.0**, open **Daycraft → Settings**, change only **Tag** to `v2.1.0`, and save. Reuse the current host folder mapped to `/data` to keep your schedule, habits, and Flow State.

For a clean start from an older install, update the existing Daycraft tile in **Settings** with these fields.

| Field | Value |
| --- | --- |
| Docker Image | `ghcr.io/zer0-dayy/daycraft` |
| Tag | `v2.1.0` |
| Volume host path | `/DATA/AppData/daycraft-v2` |
| Volume container path | `/data` |
| Icon URL | [Version 2 icon](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/v2.0.0/daycraft/static/icon.png) |

Keep the existing port mapping and save. The old database remains in its original folder, so changing back to the old image and mount restores the previous install. If you want to continue an existing habit database, back it up and use its original mount with the new image. Past task entries stay in the database, and the checklist and Flow State use habit records. [Version 1 backup and recovery steps](https://github.com/Zer0-Dayy/Daycraft/blob/v1.0.2/README.md#update-an-existing-casaos-install)

### Docker Compose

```bash
git clone --branch v2.1.0 https://github.com/Zer0-Dayy/Daycraft.git
cd Daycraft
docker compose up -d
```

## Use Daycraft

- **Home** shows this week from Monday to Sunday, with today highlighted. On desktop the whole time range fits across the timetable. On phones you can scroll sideways to see more hours. Select a block to read its exact start, end, and duration.
- **Schedule Builder** edits one repeating timetable for classes, study, workouts, and other plans. Adjust the daily hours and use **Zoom** for more editing room. Add, move, resize, copy, or duplicate colored blocks, then use **Save schedule** to update Home.
- **Habits** manages recurring checklists and reusable subtasks. Check off today’s habits on Home. Completions are editable until midnight in the tracker’s timezone.
- **Flow State** counts completed habits for the last 365 days. See it below today’s checklist or in **Activity**. Selecting a date shows its count.

## Data and configuration

Daycraft uses one shared tracker without login, intended for a private home network. On a new CasaOS install, SQLite stores schedules, habits, and completion history in `/DATA/AppData/daycraft-v2/daycraft.sqlite3`. Keep the same host data folder when restarting, updating, or replacing the container.

Set `DAYCRAFT_TZ` to your IANA timezone in Compose or CasaOS. The default is `Africa/Tunis`. It determines the current week and today’s highlight on Home, along with the midnight lock for habit completions. Back up Daycraft by stopping the container and copying its data directory.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests
flask --app daycraft run --port 3003
```

GitHub Actions runs the checks and publishes images to GitHub Container Registry for version tags.
