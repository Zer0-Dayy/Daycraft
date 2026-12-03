# Daycraft

Daycraft is a self-hosted checklist for tasks and habits with repeat schedules, reusable subtasks, and a year of activity. It starts with an empty tracker.

## Install on CasaOS

### Import the Compose file

1. If Beaver is still using host port **3003**, stop it from its CasaOS tile to free that port.
2. Open **Custom Install** in CasaOS, choose **Import**, and paste the contents of [compose.yaml](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/main/compose.yaml).
3. Install and open the **Daycraft** tile, or visit `http://YOUR_CASAOS_IP:3003`.

The Compose file pulls the public `v1.0.2` image for AMD64 and ARM64. In the CasaOS review screen, verify that **Volumes** maps `/DATA/AppData/daycraft` on the host to `/data` in the container.

### Update an existing CasaOS install

Back up the existing container before saving a new tag or changing its volume. In a shell on your CasaOS server, list the containers and replace `YOUR_DAYCRAFT_CONTAINER` with the old container's name. Run these commands in the same shell.

```bash
sudo docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
daycraft_container=YOUR_DAYCRAFT_CONTAINER
sudo docker inspect "$daycraft_container" --format '{{json .Mounts}}'
sudo docker stop "$daycraft_container" &&
  daycraft_backup="$(sudo mktemp -d /DATA/AppData/daycraft-backup.XXXXXX)" &&
  sudo docker cp "$daycraft_container:/data/." "$daycraft_backup/" &&
  sudo ls -lah "$daycraft_backup"
```

- If the old container already mounts a persistent host folder at `/data` and it contains your database, keep that folder in **Volumes**.
- To switch to the standard host folder, copy a backup containing `daycraft.sqlite3` into an empty `/DATA/AppData/daycraft` before editing the volume. Keep the original backup.

```bash
sudo mkdir -p /DATA/AppData/daycraft
if sudo test -s "$daycraft_backup/daycraft.sqlite3" &&
   [ -z "$(sudo ls -A /DATA/AppData/daycraft)" ]; then
  sudo cp -a "$daycraft_backup/." /DATA/AppData/daycraft/
else
  echo "Database missing from backup or destination is nonempty. Check both folders before continuing."
fi
```

Open **Daycraft → Settings** in CasaOS. Set the image to `ghcr.io/zer0-dayy/daycraft` and the tag to `v1.0.2`. Set the **Volumes** row to your persistent host folder and container path `/data`. Keep your existing web and host ports, save the settings, and reopen Daycraft. If the container was kept stopped, click **Start**. Save a test task, use **Restart** on the tile, and confirm the task is still there.

If the old container is empty after a reboot, check whether an earlier container or the previous Docker volume still has its database. Run `sudo docker volume ls --filter name=daycraft` to locate old volumes. For a volume that exists, `sudo docker volume inspect --format '{{.Mountpoint}}' VOLUME_NAME` shows where to look for `daycraft.sqlite3` on a standard local Docker installation. Keep old containers, volumes, and backups until you have verified the updated tracker. A new install can only recover records from an existing database or backup.

For an existing install managed directly with Docker Compose that uses the named volume `daycraft-data`, keep your current Compose file. Back up the container as above, change only the image to `ghcr.io/zer0-dayy/daycraft:v1.0.2`, and run `docker compose up -d --pull always` to reuse that volume.

### Build directly on the CasaOS host

```bash
git clone https://github.com/Zer0-Dayy/Daycraft.git
cd Daycraft
docker build -t ghcr.io/zer0-dayy/daycraft:v1.0.2 .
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

Daycraft uses one shared tracker without login, intended for a private home network. On CasaOS, SQLite is stored at `/DATA/AppData/daycraft/daycraft.sqlite3` by default. Keep the same data mount when upgrading or replacing the container. To back up the tracker, stop the container and copy the data folder before restarting it. A persistent Docker named volume also works for deployments managed directly with Docker Compose.

Set `DAYCRAFT_TZ` in Compose to your IANA timezone. The default is `Africa/Tunis`. It controls date rollover for every device. Existing records keep their stored calendar date if you change the timezone.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests
flask --app daycraft run --port 3003
```

GitHub Actions runs the checks and publishes AMD64 and ARM64 images to GitHub Container Registry for tags such as `v1.0.2`.
