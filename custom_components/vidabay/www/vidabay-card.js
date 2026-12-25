/* VidaBay card: put text, emoji and stickers on a photo and send it to a Snap. */

const DOMAIN = "vidabay";
const FONT_URL = `/${DOMAIN}/text.ttf`; // the font the integration draws with
const SCREEN = 400; // pixels of the Snap; outlines are given in pixels
const OUTLINE = 3;
const COLORS = { black: "#000", white: "#fff", red: "#f00", yellow: "#ff0" };
const EMOJIS = ["❤️", "😍", "😘", "🥰", "😂", "🤗", "😎", "🥳", "🎉", "🎂", "🎁", "🌹", "🌞", "⭐", "🔥", "👍", "🐶", "🐱"];
const PAGE = 60; // pictures per page in the picker
const PHOTO_SIDE = 1600; // uploads are shrunk to this many pixels
const STICKER_SIDE = 800;
const MAX_UPLOADS = 10; // same as in const.py
const APP_LOOK = { brightness: 0, contrast: 100, saturation: 136, sharpness: 100 };
const APP_DITHERING = "soft";
const LIMITS = { text: [4, 50], emoji: [5, 100], sticker: [5, 100] };

const TEXTS = {
  en: {
    edit: "Edit", preview: "Preview", photo: "Photo", text: "Text", emoji: "Emoji", sticker: "Sticker",
    undo: "Undo", clear: "New", choose_photo: "Choose a photo", choose_sticker: "Choose a sticker",
    empty: "Choose a photo, or start with text on white.", hint: "Tap the photo, text or a sticker to change it.",
    random: "Random photo", from_device: "From this device", other_photo: "Other photo", remove: "Remove",
    zoom: "Zoom", size: "Size", rotate: "Rotate", color: "Colour", outline: "Outline", none: "None",
    black: "Black", white: "White", red: "Red", yellow: "Yellow", your_text: "Your text",
    emoji_input: "Your own emoji", brightness: "Brightness", contrast: "Contrast", saturation: "Saturation",
    sharpness: "Sharpness", dithering: "Dithering", app_look: "Like the VidaBay app", send: "Send to the Snap",
    sent: "The Snap shows your picture", close: "Close", back: "Back", more: "Show more", nothing: "No images here.",
    loading: "Loading…", no_dock: "No VidaBay dock found.", failed: "That did not work", drag_photo: "Drag the photo to move it.",
    dock: "Dock", title: "Title", description: "Design a picture and send it to a VidaBay Snap.",
    turn_handle: "Resize and rotate",
  },
  de: {
    edit: "Bearbeiten", preview: "Vorschau", photo: "Foto", text: "Text", emoji: "Emoji", sticker: "Sticker",
    undo: "Zurück", clear: "Neu", choose_photo: "Foto wählen", choose_sticker: "Sticker wählen",
    empty: "Wähle ein Foto oder leg mit Text auf Weiß los.", hint: "Tippe auf Foto, Text oder Sticker, um etwas zu ändern.",
    random: "Zufallsfoto", from_device: "Von diesem Gerät", other_photo: "Anderes Foto", remove: "Entfernen",
    zoom: "Zoom", size: "Größe", rotate: "Drehen", color: "Farbe", outline: "Rand", none: "Ohne",
    black: "Schwarz", white: "Weiß", red: "Rot", yellow: "Gelb", your_text: "Dein Text",
    emoji_input: "Eigene Emojis", brightness: "Helligkeit", contrast: "Kontrast", saturation: "Sättigung",
    sharpness: "Schärfe", dithering: "Dithering", app_look: "Wie in der VidaBay-App", send: "Auf den Snap senden",
    sent: "Der Snap zeigt dein Bild", close: "Schließen", back: "Zurück", more: "Mehr anzeigen", nothing: "Hier sind keine Bilder.",
    loading: "Lädt …", no_dock: "Kein VidaBay-Dock gefunden.", failed: "Das hat nicht geklappt", drag_photo: "Zieh am Foto, um es zu verschieben.",
    dock: "Dock", title: "Titel", description: "Bild gestalten und an einen VidaBay Snap senden.",
    turn_handle: "Größe und Drehung ändern",
  },
};

const texts = (hass) => {
  const language = (hass?.locale?.language || hass?.language || "en").split("-")[0];
  return { ...TEXTS.en, ...TEXTS[language] };
};
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);
const round = (value) => Math.round(value * 100) / 100;

/** Create an element; "on…" props are listeners, other props attributes. */
const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
};
const icon = (name) => el("ha-icon", { icon: `mdi:${name}` });

// Designs survive a change of the dashboard view, until the page is reloaded.
const designs = new Map();
const newDesign = () => ({ photo: null, crop: { x: 50, y: 50, zoom: 1 }, items: [], next: 1 });

const STYLE = `
  :host { display: block; }
  ha-card { display: block; padding: 16px; overflow: hidden; }
  .body { display: flex; flex-direction: column; gap: 12px; container: body / inline-size; }
  h2 { margin: 0; font-size: var(--ha-font-size-xl, 20px); font-weight: 500; color: var(--primary-text-color); }
  button, select, textarea, input { font: inherit; color: var(--primary-text-color); }
  button { cursor: pointer; background: none; border: 1px solid var(--divider-color); border-radius: 12px;
    min-height: 44px; padding: 6px 12px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; }
  button:hover { border-color: var(--primary-color); }
  button:focus-visible, .item:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button[disabled] { opacity: .5; cursor: default; }
  [hidden] { display: none !important; }
  .tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px; border-radius: 14px; background: var(--secondary-background-color); }
  .tabs button { border-color: transparent; min-height: 40px; }
  .tabs button[aria-selected=true] { background: var(--card-background-color); border-color: var(--primary-color); color: var(--primary-color); }
  .stage { position: relative; width: 100%; max-width: 480px; margin: 0 auto; aspect-ratio: 1; container-type: size;
    overflow: hidden; background: #fff; border-radius: 8px; box-shadow: 0 0 0 1px var(--divider-color); user-select: none; -webkit-user-select: none; }
  .stage.photo-on { touch-action: none; cursor: move; box-shadow: 0 0 0 3px var(--accent-color); }
  .photo { position: absolute; max-width: none; pointer-events: none; }
  .empty { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
    padding: 24px; text-align: center; color: #444; }
  .empty button { color: #111; background: #fff; border-color: #888; }
  .item { position: absolute; color: #000; touch-action: none; cursor: move; line-height: 1; z-index: 1; transform-origin: center; }
  .item.text { z-index: 2; font-family: "VidaBay Text", sans-serif; white-space: pre-wrap; overflow-wrap: break-word; text-align: center;
    width: max-content; max-width: 94cqw; line-height: 1.2; paint-order: stroke fill; }
  .item.emoji { white-space: nowrap; }
  .item img { display: block; height: 100%; pointer-events: none; }
  .item.on { outline: 2px dashed var(--accent-color); outline-offset: 4px; z-index: 3; }
  .handle { position: absolute; right: -20px; bottom: -20px; width: 32px; height: 32px; min-height: 0; padding: 0; border-radius: 50%;
    background: var(--accent-color); color: var(--text-accent-color, #fff); border: 2px solid #fff; cursor: nwse-resize; touch-action: none;
    font-size: 16px; line-height: 1; --mdc-icon-size: 18px; -webkit-text-stroke: 0; }
  .guide { position: absolute; background: var(--accent-color); z-index: 4; pointer-events: none; }
  .guide.v { left: 50%; top: 0; bottom: 0; width: 1px; } .guide.h { top: 50%; left: 0; right: 0; height: 1px; }
  .result { position: absolute; inset: 0; width: 100%; height: 100%; background: #fff; z-index: 5; }
  .busy { position: absolute; inset: 0; z-index: 6; display: grid; place-items: center; background: rgba(255, 255, 255, .6); color: #111; }
  .tools { display: grid; grid-template-columns: repeat(6, 1fr); gap: 6px; }
  @container body (max-width: 330px) { .tools { grid-template-columns: repeat(3, 1fr); } .row, .row.wide { grid-template-columns: 72px 1fr; } .row output { display: none; } }
  .tools button { flex-direction: column; gap: 2px; padding: 8px 4px; font-size: 12px; min-width: 0; }
  .panel { display: flex; flex-direction: column; gap: 12px; }
  .hint { color: var(--secondary-text-color); font-size: 14px; text-align: center; }
  .row { display: grid; grid-template-columns: 92px 1fr 52px; align-items: center; gap: 10px; min-height: 40px; }
  .row output { text-align: right; font-variant-numeric: tabular-nums; color: var(--secondary-text-color); }
  .row.wide { grid-template-columns: 92px 1fr; }
  input[type=range] { width: 100%; accent-color: var(--primary-color); height: 32px; margin: 0; }
  textarea, input[type=text], select { width: 100%; box-sizing: border-box; background: var(--secondary-background-color);
    border: 1px solid var(--divider-color); border-radius: 10px; padding: 10px; font-size: 16px; }
  textarea { resize: vertical; min-height: 44px; }
  .swatches, .emojis, .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  .swatches button { width: 40px; min-height: 40px; padding: 0; border-radius: 50%; border: 2px solid var(--divider-color); font-size: 12px; }
  .swatches button[aria-pressed=true] { outline: 3px solid var(--primary-color); outline-offset: 2px; }
  .emojis button { width: 44px; padding: 0; font-size: 22px; }
  .actions button { flex: 1 1 auto; }
  .remove { color: var(--error-color); }
  .send { position: relative; overflow: hidden; min-height: 52px; border: 0; font-weight: 500;
    background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .send .bar { position: absolute; inset: 0 auto 0 0; background: rgba(255, 255, 255, .28); transition: width .4s; }
  .send span, .send ha-icon { position: relative; }
  .send[disabled].running { opacity: 1; }
  .message { padding: 10px 12px; border-radius: 10px; border: 1px solid var(--error-color); color: var(--primary-text-color); }
  .message.good { border-color: var(--success-color); }
  dialog { width: min(720px, 94vw); height: min(760px, 90vh); padding: 0; border: 0; border-radius: 20px; color: var(--primary-text-color);
    background: var(--card-background-color, #fff); }
  dialog::backdrop { background: rgba(0, 0, 0, .5); }
  .picker { display: flex; flex-direction: column; height: 100%; }
  .picker header { display: flex; align-items: center; gap: 8px; padding: 12px; border-bottom: 1px solid var(--divider-color); }
  .picker header strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }
  .picker header button { padding: 6px; width: 44px; }
  .picker .actions { padding: 12px 12px 0; }
  .grid { flex: 1; min-height: 0; overflow-y: auto; display: grid; grid-auto-rows: max-content; gap: 8px; padding: 12px; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); align-content: start; }
  .tile { flex-direction: column; padding: 4px; gap: 4px; font-size: 12px; min-width: 0; }
  .tile .thumb { width: 100%; aspect-ratio: 1; display: grid; place-items: center; border-radius: 8px; overflow: hidden; background: var(--secondary-background-color); --mdc-icon-size: 36px; }
  .tile img { width: 100%; height: 100%; object-fit: cover; }
  .tile span { width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; }
  .grid .full { grid-column: 1 / -1; }
`;

class VidaBayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "edit";
    this._selected = null; // item key, "photo" or null
    this._history = [];
    this._pointers = new Map();
    this._nodes = new Map(); // item key -> element on the stage
    this._browsing = 0; // newest request of the picker
  }

  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    const label = texts(document.querySelector("home-assistant")?.hass);
    return {
      schema: [
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "title", selector: { text: {} } },
      ],
      computeLabel: (field) => (field.name === "device_id" ? label.dock : label.title),
    };
  }

  getCardSize() {
    return 9;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  setConfig(config) {
    this._config = config || {};
    this._built = false;
    if (this._hass) this.hass = this._hass;
  }

  /** Runs for every state change in Home Assistant, so skip what is not ours. */
  set hass(hass) {
    const before = this._hass;
    this._hass = hass;
    const same = (key) => before?.[key] === hass[key];
    const settled = this._built && ["entities", "devices", "locale", "formatEntityState"].every(same);
    if (settled && Object.values(this._entities).every((id) => before.states[id] === hass.states[id])) return;
    if (!settled) this._find();
    if (!this._built || before.locale?.language !== hass.locale?.language || this._builtFor !== this._deviceId) this._build();
    this._update();
  }

  disconnectedCallback() {
    clearTimeout(this._doneTimer);
    this._pointers.clear();
    this._gesture = null;
  }

  // --- dock and its entities ----------------------------------------------

  _find() {
    const { entities = {}, devices = {} } = this._hass;
    const mine = Object.values(entities).filter((entry) => entry.platform === DOMAIN);
    const known = (id) => mine.some((entry) => entry.device_id === id);
    const wanted = this._config?.device_id;
    this._deviceId = wanted ? (known(wanted) ? wanted : undefined) : mine[0]?.device_id;
    this._entities = {};
    for (const entry of mine) {
      if (entry.device_id === this._deviceId) {
        this._entities[`${entry.entity_id.split(".")[0]}.${entry.translation_key}`] = entry.entity_id;
      }
    }
    const device = devices[this._deviceId];
    this._entryId = device?.primary_config_entry || device?.config_entries?.[0];
  }

  _state(key) {
    return this._hass.states[this._entities[key]];
  }

  get _design() {
    if (!designs.has(this._deviceId)) designs.set(this._deviceId, newDesign());
    return designs.get(this._deviceId);
  }

  get _empty() {
    return !this._design.photo && !this._design.items.length;
  }

  get _item() {
    return this._design.items.find((item) => item.key === this._selected);
  }

  get _sending() {
    return this._waiting || this._state("sensor.status")?.state === "sending";
  }

  // --- changes and undo ----------------------------------------------------

  _remember(design = JSON.stringify(this._design)) {
    this._history.push(design);
    if (this._history.length > 50) this._history.shift();
  }

  _undo() {
    if (!this._history.length) return;
    designs.set(this._deviceId, JSON.parse(this._history.pop()));
    this._nodes.clear();
    if (!this._item && this._selected !== "photo") this._selected = null;
    if (!this._design.photo && this._selected === "photo") this._selected = null;
    this._draw();
  }

  /** Change the design, with undo. Moves of one slider count as one change. */
  _change(apply, tag) {
    if (!tag || tag !== this._lastTag) this._remember();
    this._lastTag = tag;
    apply(this._design);
    this._drawStage();
    this._updateTools();
  }

  _select(key) {
    this._lastTag = null;
    if (this._selected === key) return;
    this._selected = key;
    this._drawStage();
    this._drawPanel();
  }

  _add(item) {
    this._change((design) => {
      item.key = design.next++;
      design.items.push({ x: 50, y: 50, rotate: 0, ...item });
    });
    this._selected = item.key;
    this._draw();
  }

  _removeSelected() {
    this._change((design) => {
      if (this._selected === "photo") design.photo = null;
      else design.items = design.items.filter((item) => item.key !== this._selected);
    });
    this._selected = null;
    this._draw();
  }

  // --- skeleton --------------------------------------------------------------

  _build() {
    this._built = true;
    this._builtFor = this._deviceId;
    this._selected = null;
    this._history = [];
    this._nodes.clear();
    this._t = texts(this._hass);
    const t = this._t;
    const root = this.shadowRoot;
    root.replaceChildren(el("style", {}, STYLE));
    const card = el("div", { class: "body" });
    root.append(el("ha-card", {}, card));
    if (this._config.title) card.append(el("h2", {}, this._config.title));
    if (!this._deviceId) {
      card.append(el("div", { class: "hint" }, t.no_dock));
      return;
    }
    loadFont();
    const tab = (key) =>
      el("button", { role: "tab", "data-tab": key, onclick: () => this._showTab(key) }, icon(key === "edit" ? "pencil" : "eye"), t[key]);
    const tool = (name, key, action) => el("button", { "data-tool": key, onclick: action }, icon(name), t[key]);
    this._ui = {
      tabs: el("div", { class: "tabs", role: "tablist" }, tab("edit"), tab("preview")),
      stage: el("div", { class: "stage" }),
      tools: el(
        "div",
        { class: "tools" },
        tool("image", "photo", () => (this._design.photo ? this._select("photo") : this._openPicker("photo"))),
        tool("format-text", "text", () => this._addText()),
        tool("emoticon-happy-outline", "emoji", () => this._add({ type: "emoji", value: EMOJIS[0], size: 20 })),
        tool("sticker-emoji", "sticker", () => this._openPicker("sticker")),
        tool("undo", "undo", () => this._undo()),
        tool("delete-sweep-outline", "clear", () => this._clear()),
      ),
      panel: el("div", { class: "panel" }),
      message: el("div", { class: "message", role: "status", hidden: true }),
      send: el("button", { class: "send", onclick: () => this._send() }),
      dialog: el("dialog", {
        onclick: (event) => event.target === this._ui.dialog && this._ui.dialog.close(),
        onclose: () => this._browsing++,
      }),
    };
    const { stage, tabs, tools, panel, message, send, dialog } = this._ui;
    stage.addEventListener("pointerdown", (event) => this._down(event));
    stage.addEventListener("pointermove", (event) => this._move(event));
    // "pointerleave" ends a mouse press that was not captured.
    for (const name of ["pointerup", "pointercancel", "pointerleave"]) stage.addEventListener(name, (event) => this._up(event));
    stage.addEventListener("keydown", (event) => this._key(event));
    card.append(tabs, stage, tools, panel, message, send, dialog);
    this._draw();
  }

  _draw() {
    if (!this._ui || !this._deviceId) return;
    this._lastTag = null;
    for (const button of this._ui.tabs.children) {
      button.setAttribute("aria-selected", String(button.dataset.tab === this._tab));
    }
    this._ui.tools.hidden = this._tab !== "edit";
    this._drawStage();
    this._drawPanel();
    this._updateTools();
    this._update();
  }

  _updateTools() {
    this._ui.tools.querySelector("[data-tool=undo]").disabled = !this._history.length;
    this._ui.tools.querySelector("[data-tool=clear]").disabled = this._empty;
    this._ui.tabs.querySelector("[data-tab=preview]").disabled = this._empty;
    this._updateSend();
  }

  // --- stage -----------------------------------------------------------------

  _drawStage() {
    const { stage } = this._ui;
    const design = this._design;
    const editing = this._tab === "edit";
    // The photo element stays, so it does not flicker while it is moved.
    let photo = stage.querySelector(".photo");
    if (photo && photo.dataset.id !== design.photo?.id) {
      photo.remove();
      photo = null;
    }
    if (design.photo && !photo) {
      photo = el("img", { class: "photo", src: design.photo.url, "data-id": design.photo.id, alt: "", draggable: "false" });
    }
    if (photo) this._placePhoto(photo);
    stage.classList.toggle("photo-on", editing && this._selected === "photo");
    const nodes = photo ? [photo] : [];
    if (this._empty) {
      nodes.push(
        el(
          "div",
          { class: "empty" },
          el("div", {}, this._t.empty),
          el("button", { onclick: () => this._openPicker("photo") }, icon("image-plus"), this._t.choose_photo),
        ),
      );
    }
    for (const item of design.items) nodes.push(this._itemNode(item, editing));
    if (editing && this._guides?.v) nodes.push(this._guide("v"));
    if (editing && this._guides?.h) nodes.push(this._guide("h"));
    if (!editing) {
      if (this._result) nodes.push(this._result);
      if (this._preparing) nodes.push(el("div", { class: "busy" }, this._t.loading));
    }
    // Leave the nodes alone while they are moved: a touch ends with its node.
    const same = nodes.length === stage.childNodes.length && nodes.every((node, index) => node === stage.childNodes[index]);
    if (same) return;
    const focused = this.shadowRoot.activeElement;
    for (const node of [...stage.childNodes]) if (!nodes.includes(node)) node.remove();
    nodes.forEach((node, index) => {
      if (stage.childNodes[index] !== node) stage.insertBefore(node, stage.childNodes[index] || null);
    });
    if (nodes.includes(focused)) focused.focus({ preventScroll: true });
  }

  _guide(name) {
    this._guideNodes ||= {};
    return (this._guideNodes[name] ||= el("div", { class: `guide ${name}` }));
  }

  /** Same part of the photo as protocol.fit_image() takes. */
  _placePhoto(node) {
    const { photo, crop } = this._design;
    const side = cropSide(photo, crop);
    const left = (photo.width * crop.x) / 100 - side / 2; // clampCrop() keeps it inside
    const top = (photo.height * crop.y) / 100 - side / 2;
    node.style.width = `${(photo.width / side) * 100}%`;
    node.style.height = `${(photo.height / side) * 100}%`;
    node.style.left = `${(-left / side) * 100}%`;
    node.style.top = `${(-top / side) * 100}%`;
  }

  _itemNode(item, editing) {
    const selected = editing && item.key === this._selected;
    let node = this._nodes.get(item.key);
    if (!node) {
      node = el("div", {
        class: `item ${item.type}`, "data-key": item.key, role: "button", tabindex: 0,
        onfocus: () => this._tab === "edit" && !this._gesture && this._select(item.key),
      });
      node.append(item.type === "sticker" ? el("img", { src: item.src, alt: "", draggable: "false" }) : "");
      node.handle = el("div", { class: "handle", title: this._t.turn_handle }, icon("arrow-top-left-bottom-right-bold"));
      this._nodes.set(item.key, node);
    }
    node.classList.toggle("on", selected);
    node.setAttribute("aria-pressed", String(selected));
    node.setAttribute("aria-label", item.type === "sticker" ? this._t.sticker : item.value);
    if (selected && !node.handle.isConnected) node.append(node.handle);
    if (!selected) node.handle.remove();
    const { style } = node;
    style.left = `${item.x}%`;
    style.top = `${item.y}%`;
    style.transform = `translate(-50%, -50%) rotate(${item.rotate}deg)`;
    if (item.type === "sticker") {
      style.height = `${item.size}cqh`;
      style.width = `${item.size * item.ratio}cqh`;
    } else {
      style.fontSize = `${item.type === "emoji" ? item.size * 0.85 : item.size}cqh`;
      const shown = item.value || " ";
      if (node.firstChild.data !== shown) node.firstChild.data = shown;
    }
    if (item.type === "text") {
      style.color = COLORS[item.color];
      style.webkitTextStroke = item.outline ? `${((2 * OUTLINE) / SCREEN) * 100}cqh ${COLORS[item.outline]}` : "";
    }
    return node;
  }

  // --- gestures ----------------------------------------------------------------

  _down(event) {
    if (this._tab !== "edit" || (event.pointerType === "mouse" && event.button !== 0)) return;
    const path = event.composedPath();
    if (path.some((node) => node.classList?.contains("empty"))) return;
    this._pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (this._pointers.size === 1) {
      const node = path.find((part) => part.classList?.contains("item"));
      const tap = node ? Number(node.dataset.key) : this._design.photo && this._selected === null ? "photo" : null;
      this._gesture = {
        moved: false,
        before: JSON.stringify(this._design),
        tap, // what a press without moving selects
        idle: !node && this._selected !== "photo", // a swipe there scrolls the page
        handle: path.some((part) => part.classList?.contains("handle")),
      };
      if (node) this._select(tap);
    }
    if (this._pointers.size > 2) return;
    if (!this._gesture.idle) {
      this._ui.stage.setPointerCapture(event.pointerId);
      if (event.pointerType === "mouse") event.preventDefault();
    }
    this._startGesture();
  }

  _startGesture() {
    const box = this._ui.stage.getBoundingClientRect();
    const item = this._item;
    const points = [...this._pointers.values()];
    const center = item && { x: box.left + (box.width * item.x) / 100, y: box.top + (box.height * item.y) / 100 };
    Object.assign(this._gesture, {
      side: box.width,
      center,
      from: points.map((point) => ({ ...point })),
      item: item && { ...item },
      crop: { ...this._design.crop },
    });
  }

  _move(event) {
    const point = this._pointers.get(event.pointerId);
    const gesture = this._gesture;
    if (!point || !gesture) return;
    point.x = event.clientX;
    point.y = event.clientY;
    const points = [...this._pointers.values()].slice(0, 2);
    const [first] = gesture.from;
    if (!gesture.moved && Math.hypot(points[0].x - first.x, points[0].y - first.y) < 4 && points.length < 2) return;
    gesture.moved = true;
    if (gesture.idle) return;
    const item = this._item;
    if (item) this._moveItem(item, gesture, points);
    else if (this._selected === "photo") this._movePhoto(gesture, points);
    this._drawStage();
  }

  _moveItem(item, gesture, points) {
    const [a, b] = points;
    const [fromA, fromB] = gesture.from;
    const start = gesture.item;
    if (gesture.handle || (b && fromB)) {
      const [p, q, fromP, fromQ] = gesture.handle ? [gesture.center, a, gesture.center, fromA] : [a, b, fromA, fromB];
      const angle = (m, n) => (Math.atan2(n.y - m.y, n.x - m.x) * 180) / Math.PI;
      item.size = round(clamp((start.size * spread(p, q)) / spread(fromP, fromQ), ...LIMITS[item.type]));
      item.rotate = snapAngle(start.rotate + angle(p, q) - angle(fromP, fromQ));
      this._syncPanel(item);
    }
    if (gesture.handle) return;
    const middle = (list, axis) => list.reduce((sum, point) => sum + point[axis], 0) / list.length;
    const from = b && fromB ? [fromA, fromB] : [fromA];
    const to = b && fromB ? [a, b] : [a];
    const place = (axis) => clamp(start[axis] + ((middle(to, axis) - middle(from, axis)) / gesture.side) * 100, 0, 100);
    const snap = (value) => (Math.abs(value - 50) < 1.5 ? 50 : round(value));
    item.x = snap(place("x"));
    item.y = snap(place("y"));
    this._guides = { v: item.x === 50, h: item.y === 50 };
  }

  _movePhoto(gesture, points) {
    const { photo, crop } = this._design;
    const [a, b] = points;
    const [fromA, fromB] = gesture.from;
    if (b && fromB) {
      crop.zoom = round(clamp((gesture.crop.zoom * spread(a, b)) / spread(fromA, fromB), 1, 5));
      this._syncPanel(crop);
    }
    const side = cropSide(photo, crop);
    crop.x = gesture.crop.x - (((a.x - fromA.x) / gesture.side) * side * 100) / photo.width;
    crop.y = gesture.crop.y - (((a.y - fromA.y) / gesture.side) * side * 100) / photo.height;
    clampCrop(photo, crop);
  }

  _up(event) {
    if (!this._pointers.delete(event.pointerId) || !this._gesture) return;
    if (this._pointers.size) {
      this._startGesture(); // go on with the other finger, without a jump
      return;
    }
    const { moved, before, tap } = this._gesture;
    this._gesture = null;
    this._guides = null;
    if (!moved && event.type === "pointerup") this._select(tap);
    if (before !== JSON.stringify(this._design)) {
      this._remember(before);
      this._lastTag = null;
      this._updateTools();
    }
    this._drawStage();
  }

  _key(event) {
    const item = this._item;
    if (!item || !event.target.classList.contains("item")) return;
    const step = event.shiftKey ? 5 : 1;
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[event.key]) {
      event.preventDefault();
      const [x, y] = moves[event.key];
      this._change(() => {
        item.x = clamp(item.x + x, 0, 100);
        item.y = clamp(item.y + y, 0, 100);
      }, `keys-${item.key}`);
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      this._removeSelected();
    }
  }

  // --- panel below the stage -----------------------------------------------------

  _drawPanel() {
    const { panel } = this._ui;
    const item = this._item;
    if (this._tab === "preview") panel.replaceChildren(...this._lookPanel());
    else if (this._selected === "photo" && this._design.photo) panel.replaceChildren(...this._photoPanel());
    else if (item) panel.replaceChildren(...this._itemPanel(item));
    else panel.replaceChildren(...(this._empty ? [] : [el("div", { class: "hint" }, this._t.hint)]));
  }

  _slider({ key, label, min, max, step, value, unit, oninput, onchange }) {
    const output = el("output");
    const input = el("input", {
      type: "range", min, max, step, "data-key": key, "aria-label": label,
      oninput: () => {
        input.show(Number(input.value));
        oninput?.(Number(input.value));
      },
      onchange: () => onchange?.(Number(input.value)),
    });
    input.show = (next) => {
      input.value = next;
      output.textContent = `${Math.round(next * 10) / 10}${unit}`;
    };
    input.show(value);
    return el("div", { class: "row" }, el("span", {}, label), input, output);
  }

  /** Sliders follow a gesture on the stage. */
  _syncPanel(values) {
    for (const input of this._ui.panel.querySelectorAll("input[type=range]")) {
      if (input.dataset.key in values) input.show(values[input.dataset.key]);
    }
  }

  _photoPanel() {
    const t = this._t;
    const { crop, photo } = this._design;
    return [
      el("div", { class: "hint" }, t.drag_photo),
      this._slider({
        key: "zoom", label: t.zoom, min: 1, max: 5, step: 0.05, value: crop.zoom, unit: "×",
        oninput: (zoom) => this._change((design) => {
          design.crop.zoom = zoom;
          clampCrop(photo, design.crop);
        }, "zoom"),
      }),
      el(
        "div",
        { class: "actions" },
        el("button", { onclick: () => this._openPicker("photo") }, icon("image-edit"), t.other_photo),
        el("button", { class: "remove", onclick: () => this._removeSelected() }, icon("delete"), t.remove),
      ),
    ];
  }

  _itemPanel(item) {
    const t = this._t;
    const set = (field) => (value) => this._change(() => (item[field] = value), `${item.key}-${field}`);
    const rows = [];
    if (item.type === "text") {
      const area = el("textarea", {
        rows: 2, maxlength: 200, placeholder: t.your_text, "aria-label": t.text,
        oninput: () => set("value")(area.value),
      });
      area.value = item.value;
      rows.push(area);
    }
    if (item.type === "emoji") {
      const pick = set("value");
      const own = el("input", {
        type: "text", placeholder: t.emoji_input, "aria-label": t.emoji_input,
        oninput: () => own.value.trim() && pick(own.value.trim()),
      });
      rows.push(el("div", { class: "emojis" }, ...EMOJIS.map((value) => el("button", { onclick: () => pick(value) }, value))), own);
    }
    const [min, max] = LIMITS[item.type];
    rows.push(
      this._slider({ key: "size", label: t.size, min, max, step: 0.5, value: item.size, unit: " %", oninput: set("size") }),
      this._slider({ key: "rotate", label: t.rotate, min: -180, max: 180, step: 1, value: item.rotate, unit: "°", oninput: set("rotate") }),
    );
    if (item.type === "text") {
      rows.push(this._swatches(t.color, "color", Object.keys(COLORS), item, set));
      rows.push(this._swatches(t.outline, "outline", ["", "white", "black"], item, set));
    }
    rows.push(
      el("div", { class: "actions" }, el("button", { class: "remove", onclick: () => this._removeSelected() }, icon("delete"), t.remove)),
    );
    return rows;
  }

  _swatches(label, field, values, item, set) {
    const buttons = values.map((value) => {
      const button = el(
        "button",
        {
          title: this._t[value || "none"], "aria-label": this._t[value || "none"], "aria-pressed": String(item[field] === value),
          onclick: () => {
            set(field)(value);
            for (const other of buttons) other.setAttribute("aria-pressed", String(other === button));
          },
        },
        value ? "" : icon("cancel"),
      );
      if (value) button.style.background = COLORS[value];
      return button;
    });
    return el("div", { class: "row wide" }, el("span", {}, label), el("div", { class: "swatches" }, ...buttons));
  }

  /** The dock's picture settings; the preview follows them by itself. */
  _lookPanel() {
    const t = this._t;
    const rows = [];
    for (const key of Object.keys(APP_LOOK)) {
      const state = this._state(`number.${key}`);
      if (!state) continue;
      const { min, max, step } = state.attributes;
      rows.push(
        this._slider({
          key, label: t[key], min, max, step, value: Number(state.state), unit: " %",
          onchange: (value) => this._call("number", "set_value", { entity_id: state.entity_id, value }),
        }),
      );
    }
    const dithering = this._state("select.dithering");
    if (dithering) {
      const select = el(
        "select",
        {
          "aria-label": t.dithering,
          onchange: () => this._call("select", "select_option", { entity_id: dithering.entity_id, option: select.value }),
        },
        ...dithering.attributes.options.map((option) =>
          el("option", { value: option }, this._hass.formatEntityState?.(dithering, option) || option),
        ),
      );
      select.value = dithering.state;
      rows.push(el("div", { class: "row wide" }, el("span", {}, t.dithering), select));
    }
    if (rows.length) {
      rows.push(el("div", { class: "actions" }, el("button", { onclick: () => this._appLook() }, icon("restore"), t.app_look)));
    }
    return rows;
  }

  async _appLook() {
    for (const [key, value] of Object.entries(APP_LOOK)) {
      const entity_id = this._entities[`number.${key}`];
      if (entity_id) await this._call("number", "set_value", { entity_id, value });
    }
    const entity_id = this._entities["select.dithering"];
    if (entity_id) await this._call("select", "select_option", { entity_id, option: APP_DITHERING });
  }

  // --- adding things ----------------------------------------------------------------

  _addText() {
    this._add({ type: "text", value: this._t.your_text, x: 50, y: 88, size: 10, color: "black", outline: "white" });
    const area = this._ui.panel.querySelector("textarea");
    area?.focus();
    area?.select();
  }

  _clear() {
    this._nodes.clear(); // the keys start again
    this._change(() => designs.set(this._deviceId, newDesign()));
    this._selected = null;
    this._draw();
  }

  /** Put a picture on the stage; `load` returns its media id, URL and size. */
  async _use(kind, load) {
    this._ui.dialog.close();
    this._setPreparing(true);
    await this._try(async () => {
      const { id, url, width, height } = await load();
      if (kind === "sticker") {
        this._add({ type: "sticker", id, src: url, ratio: width / height, size: 30 });
        return;
      }
      this._change((design) => {
        design.photo = { id, url, width, height };
        design.crop = { x: 50, y: 50, zoom: 1 };
      });
      this._selected = "photo";
      this._draw();
    });
    this._setPreparing(false);
    if (this._tab === "preview") await this._prepare(); // opened while it was loading
  }

  _useMedia(kind, id) {
    return this._use(kind, () => this._loadMedia(id));
  }

  async _loadMedia(id) {
    const { url } = await this._hass.callWS({ type: "media_source/resolve_media", media_content_id: id });
    const image = await loadImage(this._hass.hassUrl(url));
    return { id, url: image.src, width: image.naturalWidth, height: image.naturalHeight };
  }

  async _useFile(kind, file) {
    if (!file) return;
    await this._use(kind, async () => {
      const { blob, width, height } = await shrink(file, kind);
      const response = await this._hass.fetchWithAuth(`/api/${DOMAIN}/upload`, { method: "POST", body: blob });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw { translation_domain: DOMAIN, translation_key: answer.message, message: response.statusText };
      return { id: answer.media_content_id, url: keepBlob(blob), width, height };
    });
  }

  _useRandom() {
    return this._use("photo", async () => {
      const { media_content_id: id } = await this._hass.callWS({
        type: `${DOMAIN}/random_image`,
        config_entry_id: this._entryId,
        ...(this._design.photo ? { avoid: this._design.photo.id } : {}),
      });
      return this._loadMedia(id);
    });
  }

  // --- picker -------------------------------------------------------------------------

  _openPicker(kind) {
    const t = this._t;
    const { dialog } = this._ui;
    const title = kind === "photo" ? t.choose_photo : t.choose_sticker;
    const file = el("input", {
      type: "file", accept: "image/*", hidden: true,
      onchange: () => this._useFile(kind, file.files[0]),
    });
    const source = this._state("select.source");
    const canRandom = kind === "photo" && source && !["unknown", "unavailable"].includes(source.state);
    const heading = el("strong", {}, title);
    const back = el("button", { "aria-label": t.back, hidden: true, onclick: () => this._browseBack() }, icon("arrow-left"));
    const grid = el("div", { class: "grid" });
    dialog.replaceChildren(
      el(
        "div",
        { class: "picker" },
        el("header", {}, back, heading, el("button", { "aria-label": t.close, onclick: () => dialog.close() }, icon("close"))),
        el(
          "div",
          { class: "actions" },
          el("button", { onclick: () => file.click() }, icon("cellphone-arrow-down"), t.from_device),
          canRandom ? el("button", { title: source.state, onclick: () => this._useRandom() }, icon("shuffle-variant"), t.random) : null,
          file,
        ),
        grid,
      ),
    );
    this._picker = { kind, title, heading, back, grid, trail: this._picker?.trail || [] };
    dialog.showModal();
    this._browse();
  }

  _browseBack() {
    this._picker.trail.pop();
    this._browse();
  }

  async _browse() {
    const { grid, heading, back, trail, kind, title } = this._picker;
    const request = ++this._browsing;
    const here = trail.at(-1);
    heading.textContent = here?.title || title;
    back.hidden = !here;
    grid.replaceChildren(el("div", { class: "hint full" }, this._t.loading));
    let children;
    try {
      const folder = await this._hass.callWS({
        type: "media_source/browse_media",
        ...(here ? { media_content_id: here.id } : {}),
      });
      children = (folder.children || []).filter(
        (child) => child.can_expand || child.media_class === "image" || child.media_content_type?.startsWith("image/"),
      );
    } catch (err) {
      if (request === this._browsing) grid.replaceChildren(el("div", { class: "hint full" }, err.message || this._t.failed));
      return;
    }
    if (request !== this._browsing) return; // closed or already elsewhere
    grid.replaceChildren();
    grid.scrollTop = 0;
    if (!children.length) grid.append(el("div", { class: "hint full" }, this._t.nothing));
    const show = (from) => {
      for (const child of children.slice(from, from + PAGE)) grid.append(this._tile(child, kind));
      if (from + PAGE < children.length) {
        const more = el("button", { class: "full", onclick: () => (more.remove(), show(from + PAGE)) }, this._t.more);
        grid.append(more);
      }
    };
    show(0);
  }

  _tile(child, kind) {
    const symbol = () => icon(child.can_expand ? "folder" : "image");
    const thumb = el("div", { class: "thumb" }, symbol());
    if (child.thumbnail) {
      this._thumbnail(child.thumbnail).then(
        (src) => {
          const image = el("img", { loading: "lazy", alt: "", src, onerror: () => image.replaceWith(symbol()) });
          thumb.replaceChildren(image);
        },
        () => undefined, // the icon stays
      );
    }
    return el(
      "button",
      {
        class: "tile", title: child.title,
        onclick: () => {
          if (!child.can_expand) {
            this._useMedia(kind, child.media_content_id);
            return;
          }
          this._picker.trail.push({ id: child.media_content_id, title: child.title });
          this._browse();
        },
      },
      thumb,
      el("span", {}, child.title),
    );
  }

  async _thumbnail(url) {
    if (!url.startsWith("/")) return url;
    const { path } = await this._hass.callWS({ type: "auth/sign_path", path: url });
    return this._hass.hassUrl(path);
  }

  // --- preview and sending ----------------------------------------------------------------

  /** What the actions vidabay.preview and vidabay.send_image take. */
  _data() {
    const { photo, crop, items } = this._design;
    const elements = items
      .filter((item) => item.type === "sticker" || item.value.trim())
      .map((item) => {
        const place = { x: `${item.x}%`, y: `${item.y}%`, anchor: "mm", size: `${item.size}%`, rotate: item.rotate };
        if (item.type === "sticker") return { type: "dlimg", url: item.id, ...place };
        if (item.type === "emoji") return { type: "emoji", value: item.value, ...place };
        return {
          type: "text", value: item.value, ...place, align: "center", max_width: "94%", color: item.color,
          ...(item.outline ? { stroke_width: OUTLINE, stroke_fill: item.outline } : {}),
        };
      });
    const data = { config_entry_id: this._entryId };
    if (photo) {
      data.media = { media_content_id: photo.id, media_content_type: "image/jpeg" };
      data.crop = { x: round(crop.x), y: round(crop.y), zoom: crop.zoom };
    }
    if (elements.length) data.elements = elements;
    return data;
  }

  _showTab(tab) {
    if (tab === this._tab) return;
    this._tab = tab;
    this._selected = null;
    this._message(null);
    if (tab === "preview") this._prepare();
    this._draw();
  }

  /** Let the dock prepare the design, one run after the other; the newest counts. */
  async _prepare() {
    if (this._waiting) return; // the preview shows what is being sent
    const run = (this._prepareRun = (this._prepareRun || 0) + 1);
    this._setPreparing(true);
    this._prepared = Promise.resolve(this._prepared).then(
      () => run === this._prepareRun && !this._empty && this._call(DOMAIN, "preview", this._data()),
    );
    await this._prepared;
    if (run === this._prepareRun) this._setPreparing(false);
  }

  _setPreparing(on) {
    this._preparing = on;
    this._ui.stage.setAttribute("aria-busy", String(on));
    if (this._tab === "preview") this._drawStage();
    this._updateSend();
  }

  async _send() {
    this._message(null);
    const data = this._data();
    this._waiting = true;
    this._updateSend();
    const ok = await this._try(() => this._hass.callService(DOMAIN, "send_image", data, undefined, false));
    this._waiting = false;
    if (ok) {
      this._message(this._t.sent, true);
      clearTimeout(this._doneTimer);
      this._doneTimer = setTimeout(() => this._message(null), 8000);
    }
    this._updateSend();
  }

  _call(domain, service, data) {
    return this._try(() => this._hass.callService(domain, service, data, undefined, false));
  }

  /** Run something and show its error; true if it worked. */
  async _try(action) {
    try {
      await action();
      return true;
    } catch (err) {
      this._message(await this._explain(err));
      return false;
    }
  }

  async _explain(err) {
    if (err?.translation_domain && err.translation_key) {
      const localize = await this._hass.loadBackendTranslation?.("exceptions", err.translation_domain);
      const text = localize?.(
        `component.${err.translation_domain}.exceptions.${err.translation_key}.message`,
        err.translation_placeholders,
      );
      if (text) return text;
    }
    return err?.message ? `${this._t.failed}: ${err.message}` : this._t.failed;
  }

  _message(text, good = false) {
    const { message } = this._ui;
    message.hidden = !text;
    message.textContent = text || "";
    message.classList.toggle("good", good);
  }

  // --- what changes in Home Assistant ---------------------------------------------------------

  _update() {
    if (!this._ui || !this._deviceId) return;
    this._updateSend();
    const image = this._state("image.preview");
    const src = image?.attributes.entity_picture && `${this._hass.hassUrl(image.attributes.entity_picture)}&state=${image.state}`;
    if (src && src !== this._result?.getAttribute("src")) {
      this._result = el("img", { class: "result", src, alt: this._t.preview, draggable: "false" });
      if (this._tab === "preview") this._drawStage();
    }
    if (this._tab === "preview") {
      const look = {};
      for (const key of Object.keys(APP_LOOK)) {
        const state = this._state(`number.${key}`);
        if (state) look[key] = Number(state.state);
      }
      const active = this.shadowRoot.activeElement?.dataset?.key;
      if (active) delete look[active]; // do not pull a slider away from the finger
      this._syncPanel(look);
      const select = this._ui.panel.querySelector("select");
      if (select && select !== this.shadowRoot.activeElement) select.value = this._state("select.dithering")?.state;
    }
  }

  _updateSend() {
    const { send } = this._ui || {};
    if (!send) return;
    const running = Boolean(this._sending);
    const step = this._state("sensor.step");
    const percent = Number(this._state("sensor.progress")?.state) || 0;
    const counted = ["transferring", "refreshing"].includes(step?.state);
    send.disabled = running || Boolean(this._preparing) || this._empty;
    send.classList.toggle("running", running);
    let label = this._t.send;
    if (running) {
      const name = step && step.state !== "idle" ? this._hass.formatEntityState?.(step) || step.state : this._t.loading;
      label = counted ? `${name} ${percent} %` : name;
    }
    const bar = send.querySelector(".bar") || el("div", { class: "bar" });
    bar.style.width = running && counted ? `${percent}%` : "0";
    if (send.dataset.label !== label) {
      send.dataset.label = label;
      send.replaceChildren(bar, icon(running ? "progress-upload" : "send"), el("span", {}, label));
    }
  }
}

/** Distance of two fingers. */
const spread = (a, b) => Math.max(Math.hypot(b.x - a.x, b.y - a.y), 1);

const snapAngle = (angle) => {
  const turned = ((((angle + 180) % 360) + 360) % 360) - 180;
  const nearest = Math.round(turned / 90) * 90;
  return Math.abs(turned - nearest) < 4 ? nearest : Math.round(turned);
};

/** Photo pixels that fill the screen. */
const cropSide = (photo, crop) => Math.min(photo.width, photo.height) / crop.zoom;

/** Keep the centre where the shown part stays inside the photo. */
const clampCrop = (photo, crop) => {
  const side = cropSide(photo, crop);
  const x = (side / photo.width) * 50;
  const y = (side / photo.height) * 50;
  crop.x = clamp(crop.x, x, 100 - x);
  crop.y = clamp(crop.y, y, 100 - y);
};

const loadImage = async (src) => {
  const image = new Image();
  image.src = src;
  await image.decode();
  return image;
};

/** Show an uploaded picture for as long as Home Assistant keeps it. */
const blobs = [];
const keepBlob = (blob) => {
  blobs.push(URL.createObjectURL(blob));
  if (blobs.length > MAX_UPLOADS) URL.revokeObjectURL(blobs.shift());
  return blobs.at(-1);
};

/** Small copy of a file, turned upright, for the upload. */
const shrink = async (file, kind) => {
  const url = URL.createObjectURL(file);
  try {
    const image = await loadImage(url);
    const side = kind === "photo" ? PHOTO_SIDE : STICKER_SIDE;
    const scale = Math.min(side / Math.max(image.naturalWidth, image.naturalHeight), 1);
    const canvas = el("canvas", {
      width: Math.max(Math.round(image.naturalWidth * scale), 1),
      height: Math.max(Math.round(image.naturalHeight * scale), 1),
    });
    const context = canvas.getContext("2d");
    if (kind === "photo") {
      context.fillStyle = "#fff"; // JPEG has no transparency
      context.fillRect(0, 0, canvas.width, canvas.height);
    }
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const type = kind === "photo" ? "image/jpeg" : "image/png";
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, type, 0.92));
    return { blob, width: canvas.width, height: canvas.height };
  } finally {
    URL.revokeObjectURL(url);
  }
};

let font;
const loadFont = () => {
  font ||= new FontFace("VidaBay Text", `url(${FONT_URL})`).load().then(
    (face) => document.fonts.add(face),
    () => undefined, // the preview still shows the right one
  );
};

if (!customElements.get("vidabay-card")) {
  customElements.define("vidabay-card", VidaBayCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "vidabay-card",
    name: "VidaBay Snap",
    description: texts(document.querySelector("home-assistant")?.hass).description,
    preview: false,
    documentationURL: "https://github.com/KindOfNerdy/ha-vidabay#card",
  });
}
