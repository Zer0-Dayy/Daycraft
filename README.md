# Daycraft 4.0.0

A private daily planner for CasaOS with a repeating weekly timetable, project tasks, independent habits and a year of Flow State history. The server runs in one Docker container with SQLite on AMD64 or ARM64. The Ubuntu and Apple Silicon Mac companions work offline with optional manual synchronization.

## Install on CasaOS

Use port **3000** for the host, container and Web UI. Keep the host folder **/DATA/AppData/daycraft-v2** mounted at **/data**. A new installation also uses this folder so the same Compose file works for upgrades. Use a trusted private network or an HTTPS gateway. Do not expose the HTTP port directly to the internet.

1. For an upgrade, stop Daycraft first and copy its entire data folder to a separate backup location. Keep any custom data mount you already use. Never run two copies on the same folder.
2. Pull the published image using the command below, or build it locally.
3. In CasaOS, open **Custom Install → Import** and paste the contents of `compose.yaml`. For an existing tile, update the image tag and keep the data folder and port mappings.
4. Visit `http://YOUR_CASAOS_IP:3000`. Read the one-time code on the host and use it to create the first administrator account. This user owns the existing timetable, palette, habits and Flow State. The setup file disappears after signup.
5. Use **Settings → Create invitation** to generate a single-use link valid for 24 hours. Open it while signed out, in a separate browser profile or in a private window. Each invited account gets an independent planner.

Pull the image for your architecture with

```bash
sudo docker pull ghcr.io/zer0-dayy/daycraft:v4.0.0
```

Or build locally from the extracted source directory with

```bash
sudo docker build -t ghcr.io/zer0-dayy/daycraft:v4.0.0 .
```

To launch from the terminal instead of CasaOS Custom Install, run the following in the directory containing compose.yaml.

```bash
sudo docker compose up -d --pull never
curl --fail http://127.0.0.1:3000/health
```

Read the administrator code after the first start.

```bash
sudo cat /DATA/AppData/daycraft-v2/setup-code.txt
```

## Install the Ubuntu companion

Download [daycraft_4.0.0_all.deb](https://github.com/Zer0-Dayy/Daycraft/releases/download/v4.0.0/daycraft_4.0.0_all.deb). On Ubuntu 26.04 Desktop, run this command from the download folder.

```bash
sudo apt install ./daycraft_4.0.0_all.deb
```

Ubuntu installs GTK 4, WebKit and the Python dependencies. Enable the Universe repository if APT cannot find a package. Launch **Daycraft** from Applications. There is one planner per Ubuntu user, protected by the Ubuntu login. Closing the window stops the private loopback server. There is no autostart, tray process or background sync. Data stays in `~/.local/share/daycraft/` or your configured XDG data directory across upgrades. Use the same APT command with a newer installer to upgrade.

## Install on an Apple Silicon Mac

Requires macOS 14 Sonoma or newer and an Apple silicon chip. The app includes its own Python runtime and uses macOS WebKit. No Docker, Homebrew or Rosetta installation is needed.

1. Download the [Daycraft DMG](https://github.com/Zer0-Dayy/Daycraft/releases/download/v4.0.0/Daycraft-4.0.0-macOS-arm64.dmg) and its [SHA-256 checksum](https://github.com/Zer0-Dayy/Daycraft/releases/download/v4.0.0/Daycraft-4.0.0-macOS-arm64.dmg.sha256).
2. In Terminal, run the following from the folder containing both downloads. Stop if the result does not say `OK`.

   ```bash
   shasum -a 256 -c Daycraft-4.0.0-macOS-arm64.dmg.sha256
   ```

3. Open the DMG, drag **Daycraft** into **Applications** and eject the disk image.
4. Launch Daycraft from Applications. The app is ad hoc signed and has no Apple notarization. If macOS blocks it because it cannot verify the developer, open **System Settings → Privacy & Security** after the first launch attempt. Choose **Open Anyway** for Daycraft only if you trust the verified download. Keep system security settings enabled.

The app works offline immediately. Each Mac user has one planner in `~/Library/Application Support/Daycraft/`. Close the window or press ⌘Q to quit. The local server exits with the app. Replacing the app leaves your data folder in place. To copy a planner without connecting to a server, export a personal Daycraft ZIP and restore it under **Settings → Backup & restore**.

## Sync manually

1. On the server, sign in to the desired account and open **Settings → Paired devices → Create pairing code**. The code expires in five minutes.
2. On the laptop, open **Settings → Home server**. Enter `home-server.local` or a LAN IP for port 3000, or use an HTTPS URL such as `https://planner.example.org`. Explicit ports are supported. Use HTTP only on a trusted private network. HTTP exposes the pairing code, device token and planner in transit.
3. Enter the code and choose **Pair server**. The companion stores its token in macOS Keychain or the Ubuntu login keyring. Allow local network access on macOS if prompted when contacting your home server. Then choose **Sync now**, review the first merge and confirm. Save schedule drafts first.
4. Choose **Sync now** whenever you return home. The laptop initiates every sync. Both copies keep independent edits, including reopened tasks, dated check-ins and deletions. Review conflicting changes and likely duplicates before committing. A timetable is resolved as one unit. If the connection drops, reconnect and press **Sync now** again.

Use **Revoke access** on the server to block a lost device. This cannot erase its offline copy. Disconnect on the laptop before changing the server address. Changing your server password revokes paired devices. Pairing does not share account passwords or other users’ records.

### ZIP backups

In **Settings → Backup & restore**, choose **Export ZIP** to download your planner. A personal ZIP includes your profile, timezone, saved theme and zoom, pictures, schedule, palette, project and habit records, trash, history, ordering and Tududi import links. Enter a password of at least 10 characters for AES-256 encryption. Without a password the personal ZIP is readable by anyone who has it. Keep a copy off the device.

Only the server administrator can select **Entire server**. Encryption is mandatory because this ZIP also includes every planner and the account password hashes. No ZIP contains active sessions, invitation codes or device tokens. Passwords for encrypted ZIPs cannot be recovered.

To restore, choose a Daycraft ZIP, enter its password if needed and select **Preview restore**. Check the date, account scope and counts before confirming replacement. Restore replaces saved data, including edits since export. A personal restore keeps the signed-in account password. A server restore signs everyone out. On a fresh server, create the initial administrator first, restore from its Settings, then use the restored administrator login. Pair devices again after restoring. Daycraft supports up to 512 MiB of uncompressed backup content. Allow disk space for staging and recovery, and configure reverse proxy upload limits accordingly.

Before replacement Daycraft saves a private `recovery-*` folder beside the database. Protect it like the live database. For emergency rollback, stop Daycraft and save the current data folder separately. In a clean data directory copy `1.sqlite3` to `daycraft.sqlite3` and each additional `N.sqlite3` to `daycraft.user-N.sqlite3` on CasaOS. For a personal restore, preserve other users’ planner files from the same installation. On Ubuntu and macOS use `planner.sqlite3` for file 1. Never mix old WAL files with restored databases.

## Migrate from Tududi

In **Settings → Import from Tududi**, choose a recovery ZIP or select **database.tar.gz** and **uploads.tar.gz** together. A single-account JSON or JSON.gz export with areas, projects and tasks is also supported. Prefer a current, consistent snapshot. An old backup contains only the records saved at its capture date.

- The recovery reader looks for Tududi 0.87’s `production.sqlite3` and project and avatar files under `projects/` and `avatars/`. It skips older SQLite snapshots, Docker images and server configuration. The ZIP can contain a parent directory. No Tududi server is required.
- Preview the counts and warnings. Optionally replace your profile picture and confirm. The preview rolls back its writes. Confirmation rechecks your files and commits the migration as a single transaction. Repeating an identical import returns the original report. Later imports skip previously mapped records, including their subtasks. This is a one-way migration.
- Titles, states, priority, deadlines, notes, checkmarks and available completion dates are retained. Missing parents create review groups under **Imported Tasks**. Missing dates remain unknown. Repeating tasks become ordinary tasks with available linked history visible in the task editor. Review warnings about unmatched history, missing covers, inconsistent checklists and skipped inbox items.
- Today stays unchanged. Imported work enters Flow State only when planned. Source passwords, sessions and API credentials are excluded. Backups must contain a single account. Use a single-user export for a multi-user installation.
- The request limit is 256 MiB, with 64 MiB per inner data archive and 128 MiB per expanded TAR. A proxy may need its upload limit raised. Uploads are validated and converted to WebP. Use JPEG, PNG or WebP under 12 MiB and 24 megapixels.
- Verify your counts, checkmarks and project covers before retiring Tududi. Keep your original backups offline.

## Use Daycraft

- **Quick entry** Type a title and press Enter. Paste up to 500 lines and select Add to append them in order. Shift+Enter adds a line. Escape clears the draft. Hover or focus a task for Today, Start, Edit and Delete, or tap ••• on touch screens.
- **Project status** Empty projects are Ideas. Adding tasks makes them Planned. Starting a task, checking a step or finishing some work moves them to In Progress. Completing every task marks them Completed. Trash, archived and cancelled tasks are excluded.
- **Ordering** Drag the grip on an Area or project task, or focus it and use arrow keys. Orders are saved per account. Filtered lists keep hidden tasks in their slots. Upgrades from 3.0 create a .pre-v3.1 backup per database.

- **Home** shows this week from Monday to Sunday, with today highlighted. On desktop the whole time range fits across the timetable. On phones you can scroll sideways to see more hours. Select a block to read its exact start, end, and duration. **Now** and **Next** show your current activity, free time and upcoming plans in the tracker timezone.
- **Schedule Builder** edits one repeating timetable for classes, study, workouts, and other plans. Adjust the daily hours and use **Zoom** for more editing room. Drag to move, drag an edge to resize, or hold the right mouse button and drag to duplicate. On touch screens, tap a block and choose **Duplicate**. Press Escape to cancel a drag. Overlaps trim or split earlier blocks. Confirm before replacing any fully covered blocks. Use **Undo** / **Redo** (Ctrl+Z / Ctrl+Y or Cmd+Z / Cmd+Shift+Z) for up to 50 changes in the draft. **Save schedule** publishes the draft to Home.
- **Colors** includes 24 presets. In the block editor, pick a color or enter a six-digit hex value, then choose **Add color**. Select a saved swatch and choose **Remove** to forget it without recoloring existing blocks. Swatch changes join the draft and sync across devices on **Save schedule**.
- **Download PDF** exports the saved week from Home or the draft from Builder. Your browser creates one A4 landscape page locally. Narrow blocks use abbreviated labels or color alone.
- **Habits** manages recurring checklists and reusable subtasks. Check off today’s habits on Home. The trash can permanently deletes the habit and its check-ins from Flow State after confirmation. Completions are editable until midnight in the tracker’s timezone.
- **Projects** organizes work under optional Areas. Create a project, upload a cover and add tasks with notes, tags, priority, deadlines and subtasks. Click an Area and use its pencil to rename or remove it. Removing an Area keeps its projects.
- **Plan My Day** lets you pick and reorder project work alongside the timetable. Deadlines suggest work without automatically assigning it. Use the × action to return a task to the backlog. A trash action moves a task and its steps to **Settings → Trash**. Restore returns it unassigned. Deleting a project permanently erases all its tasks, including those in Trash, and its picture.
- **Carry-over** keeps unfinished assignments on every subsequent local day until completion or removal. Daycraft catches up on the first dashboard or planner request after midnight, including after downtime. Missed habits expire. Changes to the account timezone affect which day is open. Moving back to a finalized date temporarily locks project changes until the calendar catches up.
- **Flow State** has All, Tasks and Habits filters. Each standalone item counts once. Checklists count steps instead of the parent. Only outstanding task steps count toward a new day. Closed task scores survive task deletions. White means nothing due, gray means 0%, and green intensity follows the day's fraction complete. The percentage above the calendar covers all due units over the last 365 days. Select any date to see its fraction and percentage.
- **Perfect Days** glow at 100%. The completion animation respects reduced motion. Streaks count consecutive perfect scheduled days within the last 365 days. Days off are skipped, and today can only break the streak after midnight. Existing history is recalculated from your recorded checklists.

## Data and upgrades

The first account uses `/data/daycraft.sqlite3`. Additional planners use separate `daycraft.user-<id>.sqlite3` files. Accounts, invitation hashes and sessions live in the primary database. Images live in the owning planner. Set `DAYCRAFT_TZ` to the default IANA timezone for new users, initially `Africa/Tunis`. Each person can choose their own timezone under Settings.

Before upgrading the original database, Daycraft saves a SQLite backup with the suffix `.pre-v4` for 3.1.x, `.pre-v3.1` for 3.0 or `.pre-v3` for older versions. Back up the whole mounted folder with Daycraft stopped, including the primary database and all user files. To roll back, stop v4, retain its folder separately, restore the pre-upgrade folder into a clean location and point the prior image at that copy with its prior port settings. Changes made after the backup will remain in the v4 copy.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests
node --test tests/*.test.mjs  # Node.js 22.7+
flask --app daycraft run --port 3000
```

Build the Debian package with `packaging/build-deb.sh`. On a local first run, read `data/setup-code.txt`. GitHub Actions runs the checks and publishes images to GitHub Container Registry for version tags.
