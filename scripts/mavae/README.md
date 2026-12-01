# Mavae Home devices

Any screen with a modern browser can be a Mavae device: a Surface, a laptop, an iPad, an Android or Fire
tablet, a Chromebook or a touch-screen PC. It's just the Home Hub page **https://hub.millitop.net/mavae**,
opened full screen.

## How the devices are linked

- **One sign-in.** Each device signs in to Home Hub with the same family login as everything else.
  Tap **👤 (your name)** at the top to switch person; it asks for that person's Home Hub PIN if they have one.
- **Your settings follow you.** Start page, favourite sleep sound, volume, sleep timer, 24-hour clock,
  routine jump and chime are saved to *you*, so any Mavae device you sign in on sets itself up your way.
- **Device settings stay with the device.** Name, room, the mode schedule (morning / day / bedtime / night)
  and the kids' camera belong to the screen, whoever is using it.
- **Every device has a name and room**, so when you send something you pick exactly where it goes.
  The picker shows 🟢 online / ⚪ offline and who's signed in, e.g. `🟢 Surface 2 · Kids' room (Rachel)`.

## Sending to a device

| What | Where from | What happens on the device |
|---|---|---|
| 💬 Message (text and/or voice) | Messages page on any Mavae device, or **/mavae/send** on a phone | Pops up with a chime; voice plays by itself |
| 📌 Memo | Same places (switch to **Memo**), or the Home Screen **Memo** button → "Also pop it up on these Mavae devices" | Pops up, and also goes on the memo board; **Got it** marks it seen |

Voice recording needs the page to be on **https** (it is at hub.millitop.net).

## Setting up a device

**Windows (Surface, laptop, PC)**: copy `setup-windows.ps1` to the device and run
`powershell -ExecutionPolicy Bypass -File .\setup-windows.ps1`. It opens Mavae Home full screen at sign-in,
keeps the screen on while plugged in, and dims it at night. `-Uninstall` undoes it.

**iPad / iPhone**: open the page in Safari → Share → **Add to Home Screen**, then open it from that icon.
Settings → Display & Brightness → Auto-Lock → **Never**. Settings → Accessibility → **Guided Access** keeps it on this app.

**Android / Fire tablet**: Chrome → ⋮ → **Add to Home screen** (or **Install app**). For a true always-on
screen, a kiosk browser such as Fully Kiosk Browser can open the URL at boot and keep the screen on.

**Chromebook / Linux**: Chrome → ⋮ → Cast, save and share → **Install page as app**, and set the screen to stay on.

The first time, sign in, then use ⚙️ to give the device a **name** and **room**.
