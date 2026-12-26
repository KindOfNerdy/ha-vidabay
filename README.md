<img src="icon.png" alt="" height="48" align="left"> 

# VidaBay Snap Dock for Home Assistant

[![GitHub stars](https://img.shields.io/github/stars/KindOfNerdy/ha-vidabay?style=social)](https://github.com/KindOfNerdy/ha-vidabay)

> [!NOTE]
> The code and documentation in this project are written with AI. I test it on my own dock.

Send photos from Home Assistant to a **VidaBay Snap**, the battery-free e-ink fridge magnet, while it sits in the **VidaBay Bluetooth Image Dock**. Pick an Immich album, an Immich person or a local media folder, press a button, and a random photo from it shows up on the Snap. Put a greeting, colour emoji or a sticker on top if you like. Automations can send a specific image too.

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
| **Send preview** (button) | Sends what the **Preview** shows: the same photo, text and emoji with the current picture settings. Handy after adjusting a setting. |
| **Status** (sensor) | `Ready`, `Sending` or `Error`. Attributes: progress, last image, last sent, last duration, last error, reachable. |
| **Step** (sensor) | What sending is doing: `Idle`, `Preparing`, `Connecting`, `Transferring` (to the dock) or `Refreshing the Snap`. |
| **Progress** (sensor) | How far `Transferring` or `Refreshing the Snap` is, each from 0 to 100 %. Otherwise 0 %. |
| **Text** (text) | Greeting the button writes at the bottom of its next image. Emptied once the Snap shows it. |
| **Emojis** (text) | Up to 8 emoji the button puts at the top right of its next image. Emptied once the Snap shows it. |
| **Preview** (image) | The last image prepared for the Snap, in its four colours: what was sent, or what `vidabay.preview` made. |
| **Brightness**, **Contrast**, **Saturation**, **Sharpness** (number, settings) | Picture settings for every photo this dock sends, see [Picture settings](#picture-settings). |
| **Dithering** (select, settings) | How the photo is put onto the four colours: `Soft`, `Fine` or `Off`. |

A transfer takes about 30 seconds. Pressing the button again meanwhile is refused.

### Card

![The card while editing, and its preview with the picture settings](docs/card.png)

The card comes with the integration: edit a dashboard, add a card and look for **VidaBay Snap** (reload the page once after installing). There is nothing to set up; with more than one dock, choose the one to use.

- **Photo** from any media source (Immich, local folders …), a random one from the selected source, or from the phone or computer you are using. Drag it to move it, pinch or use the slider to zoom.
- **Text, emoji and stickers** anywhere you like. Drag them around; pinch or pull the round handle to resize and rotate. Arrow keys work as well.
- **Preview** shows the picture as the Snap will show it, with the [picture settings](#picture-settings) below it.
- **Send** shows each step and its progress.

Photos from your device are shrunk and kept in Home Assistant's memory only (the last 10, until a restart). Your design stays while you switch views, until you reload the page.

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

The image is cropped to the middle. `crop` shows another part: `x` and `y` are its centre in percent of the image, `zoom` goes from 1 to 10.

```yaml
  crop:
    x: 30
    y: 40
    zoom: 1.5
```

### Text, emoji and stickers

Add `elements` to draw on top of the image. Leave out `media` to draw on white.

```yaml
action: vidabay.send_image
data:
  media:
    media_content_id: media-source://media_source/local/photos/beach.jpg
    media_content_type: image/jpeg
  elements:
    - type: emoji
      value: "❤️🤗"
      x: 96%
      y: 4%
      anchor: rt
      size: 18%
    - type: text
      value: "Happy birthday!"
      x: 50%
      y: 96%
      anchor: md
      size: 32
      color: red
      stroke_width: 3
      stroke_fill: white
```

Elements follow the [OpenDisplay Language](https://opendisplay.org/protocol/open-display-language.html), drawn by [odl-renderer](https://github.com/OpenDisplay/odl-renderer). Positions and sizes take pixels or percentages of the 400 × 400 screen. The ones you'll use most:

| Type | What it draws | Main fields |
|---|---|---|
| `text` | Text in `black`, `white`, `yellow` or `red` | `value`, `x`, `y`, `size`, `color`, `anchor`, `max_width`, `stroke_width`, `stroke_fill`, `rotate` |
| `emoji` | Colour emoji (Noto Color Emoji), up to 8 per element | `value`, `x`, `y`, `size` (height), `anchor` (`l`/`m`/`r` + `t`/`m`/`b`), `rotate` |
| `icon` | A [Material Design Icon](https://pictogrammers.com/library/mdi/) | `value` (e.g. `mdi:heart`), `x`, `y`, `size`, `color`, `rotate` |
| `dlimg` | A sticker: another image, PNG transparency kept | `url` (`media-source://…`), `x`, `y`, `rotate`, and either `size` (height) with `anchor`, or `xsize`, `ysize`, `resize_method` |

`rectangle`, `circle`, `ellipse` and `line` work as well; other ODL types are not accepted. `rotate` is in degrees, clockwise. Text and icons go up to 200 px, emoji up to the screen height. Text, icons and shapes are drawn after dithering in the screen's own colours, so they stay sharp; they always lie on top of emoji and stickers. Emoji and stickers are dithered together with the photo. Stickers only come from media sources: URLs and file paths are refused. Values can use templates, e.g. `value: "{{ now().strftime('%d.%m.') }}"`.

The button uses the **Text** and **Emojis** entities with fixed positions: emoji at the top right, text at the bottom, wrapped if it is long. Both are emptied after a successful send; after an error they stay for the next try.

### Action `vidabay.preview`

Takes the same fields as `vidabay.send_image`, but only prepares the image and shows it in the **Preview** entity. Nothing is sent, so you can try out positions before the dock is in range. With `response_variable` it also returns the image as PNG data URL.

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

### Picture settings

The Snap shows only black, white, yellow and red, so every photo is dithered: mixed colours become a pattern of dots. The settings on the dock's device page change how that looks. They apply to the photo, emoji and stickers, not to text, icons and shapes. When you change one, the **Preview** shows the last image again with the new values after half a second. **Send preview** then puts exactly that on the Snap, without picking a new photo.

| Setting | Range | Default | What it does |
|---|---|---|---|
| Brightness | -50 to 50 % | 0 % | Lifts or lowers the mid tones; white and black stay. |
| Contrast | 50 to 200 % | 100 % | More contrast gives larger plain areas. |
| Saturation | 0 to 400 % | 136 % | Boosts colours, so skin tones reach yellow and red instead of grey dots. The default is what the VidaBay app always adds. |
| Sharpness | 0 to 300 % | 100 % | Sharpens edges before dithering. |
| Dithering | Soft, Fine, Off | Soft | `Soft` works like the VidaBay app: calm areas, a bit darker. `Fine` (Floyd-Steinberg) keeps more detail but looks grainy. `Off` takes the nearest colour: fine for graphics, not for photos. |

## How it works

The dock is a Bluetooth-to-NFC bridge. Home Assistant connects to it, proves it is allowed to (a check value derived from the dock's own Bluetooth address), and the dock reports its screen size and colours. The integration crops the photo to the screen, adds emoji and stickers, applies the picture settings and dithers it onto the Snap's four colours. Text, icons and shapes come on top in the screen's pure colours. Then it sends the image in small packets; the dock writes it to the Snap over NFC and reports the progress.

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

`send` takes the picture settings as options too, e.g. `--brightness 20 --dithering fine` (see `--help`).

## Related projects

- [Inkframe](https://github.com/Zamua/inkframe): an offline iPhone app that writes photos straight to the Snap over NFC, no dock needed. You build it yourself with Xcode.

## Support

Problems and ideas go to the [issues](https://github.com/KindOfNerdy/ha-vidabay/issues).

Enjoying the integration? A ⭐ on GitHub helps others find it, or [buy me a coffee on Ko-fi](https://ko-fi.com/kindofnerdy) ☕

## License

[MIT](LICENSE). The bundled emoji font [Noto Color Emoji](https://github.com/googlefonts/noto-emoji) is licensed under the [SIL Open Font License 1.1](custom_components/vidabay/fonts/OFL.txt).
