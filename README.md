# Daycraft

Daycraft is a self-hosted checklist for tasks and habits with repeat schedules, reusable subtasks, and a year of activity. It starts with an empty tracker.

## Install on CasaOS

### Import the Compose file

1. If Beaver is still using host port **3003**, stop it from its CasaOS tile to free that port.
2. In CasaOS, open the App Store, choose **Custom Install**, then **Import** and paste the contents of [compose.yaml](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/main/compose.yaml).
3. Install and open the **Daycraft** tile, or visit `http://YOUR_CASAOS_IP:3003`.

The Compose file uses the `v1.0.0` image for AMD64 and ARM64. GitHub Container Registry initially makes new packages private. If the image is unavailable to CasaOS, use the local build below. A package owner can make the image public in the [package settings](https://github.com/users/Zer0-Dayy/packages/container/package/daycraft) to enable anonymous pulls.

### Build directly on the CasaOS host

```bash
git clone https://github.com/Zer0-Dayy/Daycraft.git
cd Daycraft
docker build -t ghcr.io/zer0-dayy/daycraft:v1.0.0 .
docker compose up -d --pull never
```

The container will appear in CasaOS. To set the icon on a manually configured tile, use [the Daycraft PNG](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/main/daycraft/static/icon.png).

If port **3003** is unavailable, change `published: "3003"` and `port_map: "3003"` in Compose to `"8080"`. Open `http://YOUR_CASAOS_IP:8080`. The container always listens on port 3003.

## Use the tracker

- Choose **New item** to add a task or habit. Use **Selected weekdays** to repeat every week on the days you select. Subtasks reappear unchecked on each scheduled date.
- Checking every subtask completes the item. Use the parent checkbox to complete or reopen the whole checklist. You can also uncheck an individual subtask.
- Use **All items** to edit a schedule or archive an item. Once you make progress on a date, its checklist stays available as it was when you started it.
- Select a square in **Flow State** to see that day’s count and open its checklist. A completed task or habit counts once.

## Data and configuration

Daycraft uses one shared tracker without login, intended for a private home network. SQLite lives in the Docker volume `daycraft-data` mounted at `/data`. Keep the volume when replacing the container. To back up the tracker, stop the container and copy the volume contents before restarting it.

Set `DAYCRAFT_TZ` in Compose to your IANA timezone. The default is `Africa/Tunis`. It controls date rollover for every device. Existing records keep their stored calendar date if you change the timezone.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests
flask --app daycraft run --port 3003
```

GitHub Actions runs the checks and publishes AMD64 and ARM64 images to GitHub Container Registry for tags such as `v1.0.0`.
