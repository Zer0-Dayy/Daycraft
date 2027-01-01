## Daycraft 4.0.0

- Install the **Ubuntu 26.04 companion** from the attached Debian package. Run `sudo apt install ./daycraft_4.0.0_all.deb` and open Daycraft from Applications.
- Pair your laptop under **Settings → Home server** using a five-minute code from **Settings → Paired devices** on CasaOS. **Sync now** merges both planners. It never runs in the background.
- Export and preview portable ZIP backups. Personal backups support optional encryption. Administrator backups include all accounts and require a password.

## CasaOS

Stop Daycraft and back up your entire data folder before upgrading. Keep your existing mount at `/data`, timezone and port **3000**. Use `ghcr.io/zer0-dayy/daycraft:v4.0.0`.

[Compose file](https://raw.githubusercontent.com/Zer0-Dayy/Daycraft/v4.0.0/compose.yaml) · [Setup, sync and recovery guide](https://github.com/Zer0-Dayy/Daycraft/blob/v4.0.0/README.md)

The Ubuntu package uses system WebKit. In a headless Ubuntu 26.04 container the app used about 303 MiB combined PSS and 0.6% idle CPU. Memory exceeded the 200 MiB design target. Usage on a physical desktop may differ.
