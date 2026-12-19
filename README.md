<img src="icon.png" alt="" height="48" align="left"> 

# VidaBay Snap Dock for Home Assistant

[![GitHub stars](https://img.shields.io/github/stars/KindOfNerdy/ha-vidabay?style=social)](https://github.com/KindOfNerdy/ha-vidabay)

Send photos from Home Assistant to a **VidaBay Snap**, the battery-free e-ink fridge magnet, while it sits in the **VidaBay Bluetooth Image Dock**. Pick an Immich album, an Immich person or a local media folder, press a button, and a random photo from it shows up on the Snap. Automations can send a specific image too.

Everything runs locally over Bluetooth. No VidaBay app, account or cloud is involved.

> [!NOTE]
> This is an unofficial community project. It is not affiliated with or endorsed by VidaBay.

## What you need

- A VidaBay Bluetooth Image Dock with a Snap in it
- Home Assistant 2026.12 or later
- Bluetooth in Home Assistant that can **connect** to devices: a local adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy/) with active connections, within reach of the dock
- Optional: the [Immich](https://www.home-assistant.io/integrations/immich/) integration for albums and people; local folders come from Home Assistant's [media folders](https://www.home-assistant.io/more-info/local-media/setup-media/)

Tested with a 400×400 dock (4 colours: black, white, yellow, red).

## Installation

This integration is not in the default HACS catalog yet.

**Home Assistant 2026.11 and later (Marketplace):**

1. Add the repository (*Add from link*, `https://github.com/KindOfNerdy/ha-vidabay`):

   [![Open your Home Assistant instance and show your custom repositories in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repositories.svg)](https://my.home-assistant.io/redirect/marketplace_repositories/)

2. Install the integration and restart Home Assistant:

   [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=KindOfNerdy&repository=ha-vidabay&category=integration)

3. Set it up. Usually Home Assistant finds the dock on its own and shows it under *Discovered*; otherwise:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=vidabay)

**With HACS:** add the repository as a custom repository of type *Integration*, then download it.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=KindOfNerdy&repository=ha-vidabay&category=integration)

## What you get

| Entity | What it does |
|---|---|
| **Source** (select) | Immich albums, Immich people and local media folders (each folder and its subfolders). The list refreshes every hour. |
| **Send image** (button) | Sends a random image of the selected source. Subfolders are included. |
| **Status** (sensor) | `Ready`, `Sending` or `Error`. Attributes: progress, last image, last sent, last duration, last error, reachable. |

A transfer takes about 30 seconds. Pressing the button again meanwhile is refused.

### Action `vidabay.send_image`

Sends one specific image and waits until the Snap shows it. Errors are reported to the caller, so automations can react.

```yaml
action: vidabay.send_image
data:
  media:
    media_content_id: media-source://media_source/local/photos/beach.jpg
    media_content_type: image/jpeg
```

With more than one dock, add `config_entry_id` to pick the dock.

### Example: a new photo every morning

```yaml
triggers:
  - trigger: time
    at: "07:00:00"
actions:
  - action: button.press
    target:
      entity_id: button.vidabay_dock_send_image
```

## How it works

The dock is a Bluetooth-to-NFC bridge. Home Assistant connects to it, proves it is allowed to (a check value derived from the dock's own Bluetooth address), and the dock reports its screen size and colours. The integration crops the photo to the screen, boosts the colours and dithers it onto the Snap's four colours. Then it sends the image in small packets; the dock writes it to the Snap over NFC and reports the progress.

## Troubleshooting

- **Dock not found:** the dock must be in range of a Bluetooth adapter or proxy that allows connections. Check *Settings → Devices & services → Bluetooth → Advertisement monitor* for a device whose manufacturer data starts with `4C 4D`.
- **Error "Snap not reached" or a timeout:** make sure the Snap sits correctly in the dock.
- **Immich images don't load:** Home Assistant fetches them from itself, so it needs a working internal URL (*Settings → System → Network*).
- **Debug logs:** add `custom_components.vidabay: debug` under `logger:` to see every packet and the dock's answers.
- **Diagnostics:** download them from the integration page; the dock's address is removed.

## Command line tool

`tools/dock.py` sends images without Home Assistant, with the same code as the integration (Python with [uv](https://docs.astral.sh/uv/)):

```bash
uv run --script tools/dock.py scan                  # find docks, print their address
uv run --script tools/dock.py send <ADDRESS> --mac <MAC> --image photo.jpg
uv run --script tools/dock.py send <ADDRESS> --mac <MAC> --image photo.jpg --dry-run
```

## Support

Problems and ideas go to the [issues](https://github.com/KindOfNerdy/ha-vidabay/issues).

Enjoying the integration? A ⭐ on GitHub helps others find it, or [buy me a coffee on Ko-fi](https://ko-fi.com/kindofnerdy) ☕

## License

[MIT](LICENSE)
