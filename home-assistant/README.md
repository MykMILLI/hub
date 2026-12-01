# Make Home Assistant look like the Home Hub Home Screen

Two pieces:

- **`themes/home_hub.yaml`**: the "Home Hub" theme (same pastel background, purple accents, rounded
  cards and fonts). Its dark mode matches Mavae bedtime mode.
- **`dashboards/home_hub.yaml`**: a "Home Hub" dashboard with two views:
  - **Home Screen**: the real Home Hub Home Screen shown inside Home Assistant, so it always matches exactly.
  - **Home**: a native Home Assistant version laid out the same way (clock, weather, calendar, cameras,
    grocery list, quick buttons) using your HA devices.

## 1. Copy the theme to millitop-host

Find Home Assistant's config folder (the folder mounted at `/config`):

```bash
ssh millitop-host "docker ps --format '{{.Names}}' | grep -i home"
ssh millitop-host "docker inspect homeassistant --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{println}}{{end}}'"
```

Use the container name from the first command if it isn't `homeassistant`. Then, from `C:\clones\homehub`
(replace `/path/to/ha-config` with the folder that maps to `/config`):

```bash
ssh millitop-host "mkdir -p /path/to/ha-config/themes"
scp home-assistant/themes/home_hub.yaml millitop-host:/path/to/ha-config/themes/
```

## 2. Turn on themes (once)

Make sure `configuration.yaml` in that folder has:

```yaml
frontend:
  themes: !include_dir_merge_named themes
```

If you added that line, restart Home Assistant (Settings → System → Restart). If it was already there, go to
Developer tools → Actions, run **`frontend.reload_themes`**.

## 3. Choose the theme

Click your name (bottom left) → **Theme: Home Hub**, and Mode: **Auto** (light by day, dark at night).
Do this on each device or user. The dashboard's views also set `theme: Home Hub` on their own.

## 4. Add the dashboard

Settings → Dashboards → **+ Add dashboard** → *New dashboard from scratch* → name it **Home Hub** → open it →
pencil (top right) → ⋮ → **Raw configuration editor** → paste all of `dashboards/home_hub.yaml` → Save.

In the **Home** view, swap the example entities for yours: `weather.home`, `calendar.family`,
`camera.kids_room`, `camera.front_door`, `todo.shopping_list`. The visual editor's entity picker lists them.
The clock card needs a recent Home Assistant; if it shows an error, update HA or delete that card.

## If the Home Screen view is blank

The Hub must allow being shown inside Home Assistant. Home Hub itself does, and home.millitop.net and
hub.millitop.net share a sign-in cookie. If a reverse proxy in front of the Hub adds
`X-Frame-Options: DENY` or a `frame-ancestors` policy, allow `https://home.millitop.net` there.
Sign in to the Hub once in the same browser if it asks.
