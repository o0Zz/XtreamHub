// XtreamHub administration. No framework, no build step.
// Text coming from the server (media names, user agents...) is only ever set as text, never as HTML.

const $ = (selector) => document.querySelector(selector);
const STATUS_PERIOD_MS = 5000;

function el(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name in element && name !== "list") element[name] = value;
    else element.setAttribute(name, value);
  }
  element.append(...children.filter((child) => child !== null && child !== undefined));
  return element;
}

// Icons drawn as lines on a 24 x 24 grid
const ICONS = {
  status: "M3 12h4l3 8 4-16 3 8h4",
  users: "M16 20v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 10a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 20v-2a4 4 0 0 0-3-3.9 M16 2.1a4 4 0 0 1 0 7.8",
  providers: "M4 4h16v6H4z M4 14h16v6H4z M8 7h.01 M8 17h.01",
  groups: "M12 3 2 8l10 5 10-5z M2 12l10 5 10-5 M2 16l10 5 10-5",
  thumbnails: "M4 4h16v16H4z M9 10.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z M20 15l-5-5L5 20",
  downloads: "M12 3v12 M7 10l5 5 5-5 M4 17v3h16v-3",
  settings: "M4 6h10 M18 6h2 M4 12h2 M10 12h10 M4 18h10 M18 18h2 M16 4v4 M8 10v4 M16 16v4",
  account: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
  logout: "M9 4H5v16h4 M15 8l4 4-4 4 M19 12H9",
  add: "M12 5v14 M5 12h14",
  edit: "M4 20h4L19 9l-4-4L4 16z M13 7l4 4",
  remove: "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v5 M14 11v5",
  refresh: "M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8 M21 3v5h-5 M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16 M8 16H3v5",
  stop: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M6 6l12 12",
  play: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M10 8.5v7l6-3.5z",
  film: "M4 4h16v16H4z M8 4v16 M16 4v16 M4 9h4 M4 15h4 M16 9h4 M16 15h4",
  tv: "M3 7h18v13H3z M8 2l4 5 4-5",
  alert: "M12 3 2 20h20z M12 10v4 M12 17h.01",
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("icon");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

// ---------------------------------------------------------------- server

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "The server does not answer");
  }
  const answer = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") showLogin();
  if (!response.ok) throw new ApiError(response.status, answer.error || `Error ${response.status}`);
  return answer;
}

let toastTimer;
function toast(message) {
  $("#toast").textContent = message;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 5000);
}

// For a button: runs once at a time, shows the error
async function run(button, action) {
  button.disabled = true;
  try { await action(); } catch (error) { toast(error.message); } finally { button.disabled = false; }
}

// ---------------------------------------------------------------- formats

function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86400)} d`;
}

function bytes(count) {
  if (count < 1e6) return `${Math.round(count / 1e3)} kB`;
  return count < 1e9 ? `${(count / 1e6).toFixed(1)} MB` : `${(count / 1e9).toFixed(2)} GB`;
}

function table(headers, rows, empty) {
  if (!rows.length) return el("p", { className: "muted" }, empty);
  return el("div", { className: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, ...headers.map((header) => el("th", { scope: "col" }, header)))),
    el("tbody", {}, ...rows.map((cells) => el("tr", {}, ...cells.map((cell) => (cell instanceof Node && cell.tagName === "TD" ? cell : el("td", {}, cell ?? ""))))))));
}

const number = (value) => el("td", { className: "number" }, String(value));
const actions = (...buttons) => el("td", { className: "actions" }, ...buttons);
const card = (title, iconName, tools, ...content) => el("section", { className: "card" },
  el("div", { className: "bar" }, el("h2", {}, icon(iconName), title), tools), ...content);
const pill = (label, kind) => el("span", { className: `pill ${kind}` }, label);

function button(label, iconName, action, className = "") {
  const element = el("button", { type: "button", className }, icon(iconName), label);
  element.addEventListener("click", () => run(element, action));
  return element;
}

// ---------------------------------------------------------------- dialogs

function openDialog(title, content) {
  const dialog = $("#dialog");
  dialog.replaceChildren(el("h2", {}, title), el("br"), content);
  dialog.showModal();
}
const closeDialog = () => $("#dialog").close();

function confirmDialog(title, message, label, action) {
  const error = el("p", { className: "error", role: "alert" });
  const confirm = el("button", { type: "button", className: "primary" }, label);
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try { await action(); closeDialog(); } catch (e) { error.textContent = e.message; confirm.disabled = false; }
  });
  openDialog(title, el("div", { className: "fields" }, el("p", {}, message), error,
    el("div", { className: "buttons" }, el("button", { type: "button", onclick: closeDialog }, "Cancel"), confirm)));
}

// ---------------------------------------------------------------- form fields
// A field is {key, label, type, help, options, when(values)}. Each widget returns {element, get()}, get() giving the value for the server.

const SECRET = "********";
const lines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);

function filterWidget(value, numeric) {
  const area = (name) => el("textarea", { rows: 3, spellcheck: false, value: (value?.[name] ?? []).join("\n") });
  const include = area("include");
  const exclude = area("exclude");
  const read = (textarea) => lines(textarea.value).map((line) => {
    if (!numeric) return line;
    if (!/^\d+$/.test(line)) throw new Error(`"${line}" is not a year`);
    return Number(line);
  });
  return {
    element: el("div", { className: "two" }, el("label", {}, "Include", include), el("label", {}, "Exclude", exclude)),
    filled: Boolean(value),
    get() {
      const result = { include: read(include), exclude: read(exclude) };
      if (!result.include.length && !result.exclude.length) return null;
      // Only what was there or is used: an empty list is not written for nothing
      for (const name of ["include", "exclude"]) if (!result[name].length && value?.[name] === undefined) delete result[name];
      return result;
    },
  };
}

function choicesWidget(names, selected) {
  const boxes = names.map((name) => el("input", { type: "checkbox", value: name, checked: selected.includes(name) }));
  return {
    element: el("div", { className: "choices" }, ...(names.length ? boxes.map((box) => el("label", { className: "check" }, box, box.value)) : [el("span", { className: "muted" }, "None yet")])),
    get() {
      const checked = boxes.filter((box) => box.checked).map((box) => box.value);
      // The order of the file is kept, it can matter
      return [...selected.filter((name) => checked.includes(name)), ...checked.filter((name) => !selected.includes(name))];
    },
  };
}

const WIDGETS = {
  text(field, value) {
    const input = el("input", { type: "text", value: value ?? "", required: Boolean(field.required), spellcheck: false, placeholder: field.placeholder ?? "" });
    return { element: input, get: () => input.value.trim() || null };
  },
  words(field, value) {
    const input = el("input", { type: "text", value: (value ?? []).join(", "), spellcheck: false, placeholder: field.placeholder ?? "" });
    return { element: input, get: () => { const words = input.value.toUpperCase().split(/[\s,]+/).filter(Boolean); return words.length ? words : null; } };
  },
  password(field, value) {
    const input = el("input", { type: "password", autocomplete: "new-password", placeholder: value ? "Unchanged" : "", required: Boolean(field.required && !value) });
    const show = el("input", { type: "checkbox", onchange: () => { input.type = show.checked ? "text" : "password"; } });
    const tools = [el("label", { className: "check" }, show, "Show what I type")];
    if (field.generate) {
      tools.push(el("button", { type: "button", onclick: () => {
        const alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        // 256 % 55 != 0: values above the last multiple are dropped so every character is as likely
        const picked = [];
        while (picked.length < 16) for (const byte of crypto.getRandomValues(new Uint8Array(32))) if (byte < 220 && picked.length < 16) picked.push(alphabet[byte % 55]);
        input.value = picked.join("");
        show.checked = true;
        input.type = "text";
      } }, "Generate"));
    }
    return { element: el("div", { className: "field" }, input, el("div", { className: "bar" }, ...tools)), get: () => input.value || (value ? SECRET : null) };
  },
  number(field, value) {
    const input = el("input", { type: "number", step: 1, value: value ?? "", required: Boolean(field.required), placeholder: field.placeholder ?? "" });
    if (field.min !== undefined) input.min = field.min;
    return { element: input, get: () => (input.value === "" ? null : Number(input.value)) };
  },
  // Seconds in the file, shown in the largest unit that gives a whole number
  period(field, value) {
    const units = [[86400, "days"], [3600, "hours"], [60, "minutes"], [1, "seconds"]];
    const unit = el("select", { "aria-label": `${field.label}: unit` }, ...units.map(([seconds, label]) => el("option", { value: seconds }, label)));
    const best = value ? units.find(([seconds]) => value % seconds === 0)[0] : (field.unit ?? 86400);
    unit.value = best;
    const input = el("input", { type: "number", min: field.min ?? 1, step: 1, value: value === null || value === undefined ? "" : value / best, placeholder: field.placeholder ?? "", "aria-label": field.label });
    return { element: el("div", { className: "period" }, input, unit), get: () => (input.value === "" ? null : Number(input.value) * Number(unit.value)) };
  },
  timezone(field, value) {
    const offsets = [];
    for (let quarter = -48; quarter <= 56; quarter++) if (quarter % 4 === 0 || [-38, -14, -10, 14, 18, 22, 23, 26, 35, 38, 42, 51].includes(quarter)) offsets.push(quarter * 900);
    if (value !== null && value !== undefined && !offsets.includes(value)) offsets.push(value);
    const name = (seconds) => {
      const minutes = Math.abs(Math.trunc(seconds / 60));
      return `UTC${seconds < 0 ? "-" : "+"}${Math.floor(minutes / 60)}${minutes % 60 ? `:${String(minutes % 60).padStart(2, "0")}` : ""}`;
    };
    const cities = { 0: "London (winter)", 3600: "Paris (winter), London (summer)", 7200: "Paris (summer)", "-18000": "New York (winter)", "-14400": "New York (summer), Montréal (summer)" };
    const input = el("select", {}, ...(field.optional ? [el("option", { value: "" }, field.optional)] : []),
      ...offsets.map((seconds) => el("option", { value: seconds }, cities[seconds] ? `${name(seconds)}: ${cities[seconds]}` : name(seconds))));
    input.value = value ?? (field.optional ? "" : 0);
    return { element: input, get: () => (input.value === "" ? null : Number(input.value)) };
  },
  date(field, value) {
    const input = el("input", { type: "date", value: value ?? "" });
    return { element: input, get: () => input.value || null };
  },
  check(field, value) {
    const input = el("input", { type: "checkbox", checked: value ?? field.default ?? false });
    return { element: input, get: () => input.checked };
  },
  select(field, value) {
    const options = [...field.options];
    if (value && !options.some(([name]) => name === value)) options.push([value, value]);
    const input = el("select", {}, ...options.map(([name, label]) => el("option", { value: name }, label)));
    input.value = value ?? field.default ?? options[0][0];
    return { element: input, get: () => input.value || null };
  },
  choices(field, value) { return choicesWidget(field.names(), value ?? []); },
  // null: everything. A list: only these
  restriction(field, value) {
    const all = el("input", { type: "checkbox", checked: value === null || value === undefined });
    const choices = choicesWidget(field.names(), value ?? []);
    const update = () => { choices.element.hidden = all.checked; };
    all.addEventListener("change", update);
    update();
    return { element: el("div", { className: "field" }, el("label", { className: "check" }, all, "Every group, future ones included"), choices.element),
      get: () => (all.checked ? null : choices.get()) };
  },
  filter(field, value) { return filterWidget(value, field.numeric); },
  types(field, value) {
    const names = ["live", "movie", "serie"];
    const include = choicesWidget(names, value?.include ?? []);
    const exclude = value?.exclude ?? [];
    return { filled: Boolean(value), element: include.element, get() {
      const chosen = include.get();
      if (!chosen.length && !exclude.length) return null;
      return value?.exclude === undefined ? { include: chosen } : { include: chosen, exclude };
    } };
  },
  order(field, value) {
    const by = el("select", {}, ...[["", "As the provider gives them"], ["name", "Name"], ["rate", "Rating"], ["year", "Year"]].map(([name, label]) => el("option", { value: name }, label)));
    const type = el("select", {}, ...[["asc", "Ascending"], ["desc", "Descending"], ["custom", "Custom (names only)"]].map(([name, label]) => el("option", { value: name }, label)));
    const custom = el("textarea", { rows: 4, spellcheck: false, value: (value?.custom ?? []).join("\n") });
    by.value = value?.by ?? "";
    type.value = value?.type ?? "asc";
    const customLabel = el("label", {}, "Expressions, best first", custom);
    const update = () => { type.disabled = !by.value; customLabel.hidden = !by.value || type.value !== "custom"; };
    by.addEventListener("change", update);
    type.addEventListener("change", update);
    update();
    return { filled: Boolean(value?.by), element: el("div", { className: "field" }, el("div", { className: "two" }, by, type), customLabel), get() {
      if (!by.value) return null;
      const result = { by: by.value, type: type.value };
      if (type.value === "custom" || value?.custom !== undefined) result.custom = lines(custom.value);
      return result;
    } };
  },
  channels(field, value) {
    const list = el("div", { className: "field" });
    const channels = [];
    const add = (channel) => {
      const name = el("input", { type: "text", value: channel?.channel_name ?? "", required: true });
      const filter = filterWidget(channel?.filter_name);
      const item = { get: () => ({ channel_name: name.value.trim(), ...(filter.get() ? { filter_name: filter.get() } : {}) }) };
      const block = el("div", { className: "channel" }, el("label", {}, "Channel name", name), filter.element,
        el("div", { className: "buttons" }, el("button", { type: "button", className: "danger", onclick: () => { channels.splice(channels.indexOf(item), 1); block.remove(); } }, icon("remove"), "Remove channel")));
      channels.push(item);
      list.append(block);
    };
    (value ?? []).forEach(add);
    return { element: el("div", { className: "field" }, list, el("button", { type: "button", onclick: () => add() }, "Add channel")), get: () => channels.map((channel) => channel.get()) };
  },
  query(field, value) {
    const area = el("textarea", { rows: 4, spellcheck: false, value: Object.entries(value ?? {}).map(([key, item]) => `${key}=${item}`).join("\n") });
    return { element: area, get() {
      const result = {};
      for (const line of lines(area.value)) {
        const [, key, item] = /^([^=]+)=(.*)$/.exec(line) ?? [];
        if (!key) throw new Error(`"${line}": key=value expected`);
        const text = item.trim();
        result[key.trim()] = typeof value?.[key.trim()] === "number" && /^\d+$/.test(text) ? Number(text) : text;
      }
      return Object.keys(result).length ? result : null;
    } };
  },
};

const GROUPED = new Set(["period", "choices", "restriction", "filter", "types", "order", "channels", "password"]);  // Several inputs: not inside one <label>

function buildFields(fields, item) {
  const widgets = fields.map((field) => {
    const widget = WIDGETS[field.type](field, item?.[field.key]);
    const help = field.help ? el("small", {}, field.help) : null;
    let row;
    if (field.type === "check") row = el("label", { className: "check strong" }, widget.element, field.label, help);
    else if (field.collapsed) row = el("details", { open: widget.filled }, el("summary", {}, field.label), help, widget.element);
    else if (GROUPED.has(field.type)) row = el("div", { className: "field", role: "group", "aria-label": field.label }, el("span", {}, field.label), widget.element, help);
    else row = el("label", {}, field.label, widget.element, help);
    return { field, widget, row };
  });
  const element = el("div", { className: "fields" }, ...widgets.map(({ row }) => row));
  const raw = (key) => { const found = widgets.find(({ field }) => field.key === key); return found && ["select", "check"].includes(found.field.type) ? found.widget.get() : undefined; };
  const update = () => {
    for (const { field, row } of widgets) {
      row.hidden = field.when ? !field.when(raw) : false;
      for (const input of row.querySelectorAll("input, select, textarea")) if (field.when) input.disabled = row.hidden;  // A hidden required input would block the form
    }
  };
  element.addEventListener("change", (event) => { if (event.target.tagName === "SELECT" || event.target.type === "checkbox") update(); });
  update();
  return { element, get: () => Object.fromEntries(widgets.filter(({ row }) => !row.hidden).map(({ field, widget }) => [field.key, widget.get()])) };
}

function form(content, get, label, save, cancel) {
  const error = el("p", { className: "error", role: "alert" });
  const submit = el("button", { className: "primary" }, label);
  return el("form", { className: "fields", onsubmit: async (event) => {
    event.preventDefault();
    error.textContent = "";
    submit.disabled = true;
    try { await save(get()); } catch (e) { error.textContent = e.message; } finally { submit.disabled = false; }
  } }, content, error, el("div", { className: "buttons" }, cancel ? el("button", { type: "button", onclick: cancel }, "Cancel") : null, submit));
}

// ---------------------------------------------------------------- what can be edited

let config = null;
const groupNames = () => config.groups.map((group) => group.name);
const providerNames = () => config.media_providers.map((provider) => provider.name);
const REGEX_HELP = "Regular expressions, one per line. Example: ^FR";

const FIELDS = {
  users: [
    { key: "username", label: "Username", type: "text", required: true },
    { key: "password", label: "Password", type: "password", required: true, generate: true, help: "To type in the player. It is never shown again here." },
    { key: "enable", label: "Enabled", type: "check", default: true },
    { key: "expiration_date", label: "Last day", type: "date", help: "Empty: never expires" },
    { key: "max_connections", label: "Streams at the same time", type: "number", min: 0, placeholder: "5", help: "0: unlimited" },
    { key: "groups", label: "Groups this user sees", type: "restriction", names: groupNames },
  ],
  media_providers: [
    { key: "name", label: "Name", type: "text", required: true },
    { key: "type", label: "Type", type: "select", options: [["xtreamcode", "Xtream Codes"], ["m3u", "M3U playlist"], ["filesystem", "Folder"], ["c411", "c411 tracker"]] },
    { key: "uri", label: "Address or folder", type: "text", help: "http://host:port, playlist address, or folder as seen by XtreamHub (/media in the container). Optional for c411." },
    { key: "username", label: "Provider username", type: "text", when: (value) => value("type") === "xtreamcode" },
    { key: "password", label: "Provider password", type: "password", when: (value) => value("type") === "xtreamcode" },
    { key: "method", label: "Loading method", type: "select", options: [["api", "api (no series)"], ["m3u", "m3u (with series)"]], when: (value) => value("type") === "xtreamcode" },
    { key: "api_key", label: "API key", type: "password", when: (value) => value("type") === "c411" },
    { key: "download", label: "Playing a movie downloads its torrent (counts on your ratio)", type: "check", when: (value) => value("type") === "c411" },
    { key: "pages", label: "Pages to read", type: "number", min: 1, placeholder: "1", help: "100 torrents each. The same movie is only listed once, so more pages give more movies", when: (value) => value("type") === "c411" },
    { key: "query", label: "Search parameters", type: "query", help: "key=value, one per line", when: (value) => value("type") === "c411" },
    { key: "refresh_period_seconds", label: "Refresh every", type: "period", help: "Empty: default of this type of provider" },
    { key: "max_connection_count", label: "Connections the provider allows", type: "number", min: 0, help: "0: no limit", when: (value) => ["xtreamcode", "m3u"].includes(value("type")) },
    { key: "filter_name", label: "Filter on the name", type: "filter", help: REGEX_HELP, collapsed: true },
  ],
  xmltv_providers: [
    { key: "name", label: "Name", type: "text", required: true },
    { key: "type", label: "Type", type: "select", options: [["xtreamcode", "Xtream Codes"]] },
    { key: "uri", label: "Address", type: "text", required: true },
    { key: "username", label: "Provider username", type: "text", required: true },
    { key: "password", label: "Provider password", type: "password", required: true },
    { key: "refresh_period_seconds", label: "Refresh every", type: "period" },
    { key: "override_timezone_seconds", label: "Timezone", type: "timezone", optional: "As announced by the guide" },
  ],
  groups: [
    { key: "name", label: "Name", type: "text", required: true },
    { key: "enable", label: "Enabled", type: "check", default: true },
    { key: "mode", label: "Mode", type: "select", options: [["movies", "Media: everything that passes the filters"], ["channels", "Channels: a list, best stream of each"]] },
    { key: "media_providers", label: "Providers", type: "choices", names: providerNames },
    { key: "category_name", label: "Category shown in the player", type: "text", help: "Empty: the category of each media" },
    { key: "filter_type", label: "Keep only", type: "types", when: (value) => value("mode") === "movies" },
    { key: "filter_name", label: "Filter on the name", type: "filter", help: REGEX_HELP, collapsed: true, when: (value) => value("mode") === "movies" },
    { key: "filter_category", label: "Filter on the category", type: "filter", help: REGEX_HELP, collapsed: true, when: (value) => value("mode") === "movies" },
    { key: "filter_genre", label: "Filter on the genre", type: "filter", help: "One per line. Example: horror", collapsed: true, when: (value) => value("mode") === "movies" },
    { key: "filter_year", label: "Filter on the year", type: "filter", numeric: true, help: "One per line", collapsed: true, when: (value) => value("mode") === "movies" },
    { key: "order", label: "Order", type: "order" },
    { key: "list", label: "Channels", type: "channels", when: (value) => value("mode") === "channels" },
    { key: "verify_alive_seconds", label: "Test the streams every", type: "period", min: 0, unit: 60, help: "Empty: never", when: (value) => value("mode") === "channels" },
  ],
};

const LANGUAGES = [["fr-FR", "Français"], ["en-US", "English"], ["de-DE", "Deutsch"], ["es-ES", "Español"], ["it-IT", "Italiano"], ["nl-NL", "Nederlands"], ["pt-PT", "Português"], ["pt-BR", "Português (Brasil)"]];

const SETTINGS = {
  general: [
    { key: "timezone_seconds", label: "Timezone", type: "timezone", help: "Used by the TV guide and the last day of the users. It does not follow summer time by itself." },
    { key: "refresh_category", label: "Category of the \"Refresh\" movie", type: "text", placeholder: "Tools", help: "A movie that reloads everything when it is played. Empty: not published" },
  ],
  source: [
    { key: "metadata_source", label: "Look for posters and synopsis on", type: "select", options: [["", "Nowhere"], ["tmdb", "TMDB"], ["imdb", "IMDb (not in the Docker image)"]], default: "" },
  ],
  tmdb: [
    { key: "api_key", label: "API key", type: "password", required: true, help: "Free, on themoviedb.org: account, Settings, API" },
    { key: "language", label: "Language", type: "select", options: LANGUAGES, default: "en-US" },
    { key: "thumb_size", label: "Poster size", type: "select", options: [["w92", "Tiny (92 px)"], ["w154", "Small (154 px)"], ["w185", "Small (185 px)"], ["w300", "Medium (300 px)"], ["w342", "Medium (342 px)"], ["w500", "Large (500 px)"], ["original", "Original (slow)"]], default: "w500" },
    { key: "backdrop_size", label: "Background size", type: "select", options: [["w300", "Small (300 px)"], ["w780", "Medium (780 px)"], ["w1280", "Large (1280 px)"], ["original", "Original (slow)"]], default: "w1280" },
  ],
  ages: [
    { key: "age_countries", label: "Show the age after the titles, as rated in", type: "words", placeholder: "DE, GB, FR", help: "Country codes, best first: the next ones are used when a title is not rated there. Example: Shrek [6+], or [?] when unknown. Empty: not shown" },
  ],
  cache: [
    { key: "cache_expiration_seconds", label: "Keep what was found for", type: "period", placeholder: "30", help: "Then it is looked for again" },
    { key: "cache_miss_expiration_seconds", label: "Try again a title that was not found after", type: "period", placeholder: "1" },
  ],
  torrent: [
    { key: "type", label: "Program", type: "select", options: [["qbittorrent", "qBittorrent"]], default: "qbittorrent" },
    { key: "uri", label: "Address", type: "text", placeholder: "http://qbittorrent:8080", help: "Empty: no download" },
    { key: "username", label: "Username", type: "text", help: "Empty: no login needed from this host" },
    { key: "password", label: "Password", type: "password" },
    { key: "max_downloads", label: "Downloads at most", type: "number", min: 0, placeholder: "0", help: "All users together, protects your ratio. 0: no limit" },
    { key: "max_downloads_hours", label: "During (hours)", type: "number", min: 1, placeholder: "24", help: "Example: 5 downloads at most during 24 hours" },
  ],
};

// ---------------------------------------------------------------- saving

async function change(path, body) {
  try {
    const answer = await api(path, { version: config.version, ...body });
    $("#restart").hidden = !answer.restart_needed;
  } catch (error) {
    if (error.status === 409) { closeDialog(); await showPage(); }
    throw error;
  }
}

function editItem(section, title, item) {
  const key = section === "users" ? "username" : "name";
  const fields = buildFields(FIELDS[section], item);
  openDialog(item ? `${title}: ${item[key]}` : `New ${title.toLowerCase()}`, form(fields.element, fields.get, "Save", async (values) => {
    await change("/api/config/save", { section, original: item ? String(item[key]) : null, item: values });
    closeDialog();
    toast(section === "users" ? "Saved and applied" : "Saved, restart to apply");
    await showPage();
  }, closeDialog));
}

function deleteItem(section, name) {
  confirmDialog("Delete", `Delete "${name}" from the configuration?`, "Delete", async () => {
    await change("/api/config/delete", { section, name });
    toast(section === "users" ? "Deleted" : "Deleted, restart to apply");
    await showPage();
  });
}

const itemActions = (section, title, item, name) => actions(
  button("Edit", "edit", async () => editItem(section, title, item)),
  button("Delete", "remove", async () => deleteItem(section, name), "danger"));

// ---------------------------------------------------------------- pages

async function loadStatus() {
  const status = await api("/api/status");
  $("#restart").hidden = !status.restart_needed;
  return status;
}

function disableUser(username) {
  confirmDialog("Disable user", `Disable "${username}"? All streams of this user stop now, and the player cannot connect until you enable the user again.`, "Disable", async () => {
    config = await api("/api/config");
    await change("/api/config/save", { section: "users", original: username, item: { enable: false } });
    await showPage();
  });
}

const tile = (iconName, value, label, kind = "") => el("div", { className: `card tile ${kind}` }, icon(iconName), el("div", {}, el("strong", {}, String(value)), el("span", { className: "muted" }, label)));

async function statusPage() {
  const status = await loadStatus();
  const now = Date.now() / 1000;
  const refresh = (name, label) => button(label, "refresh", async () => { await api("/api/providers/refresh", { name }); toast("Refresh started"); });
  const failed = status.media_providers.filter((provider) => provider.ok === false).length;
  const media = status.groups.reduce((total, group) => total + group.count, 0);
  return [
    el("div", { className: "tiles" },
      tile("play", status.streams.length, status.streams.length === 1 ? "stream now" : "streams now"),
      tile("film", media.toLocaleString(), "media published"),
      tile(failed ? "alert" : "providers", failed || status.media_providers.length, failed ? "providers failed" : "providers", failed ? "bad" : "")),
    card("Watching now", "play", null, table(["User", "Media", "Address", "Player", "Since", "Sent", ""], status.streams.map((stream) => [
      stream.username, stream.media ?? "Unknown", stream.client_ip, el("span", { className: "muted" }, stream.user_agent ?? ""),
      number(duration(now - stream.started)), number(bytes(stream.bytes_sent)),
      actions(
        button("Disconnect", "stop", async () => { await api("/api/streams/disconnect", { stream_id: stream.stream_id }); toast("Disconnected, refused for one minute"); await showPage(); }),
        button("Disable user", "users", async () => disableUser(stream.username), "danger")),
    ]), "Nobody is watching.")),
    card("Providers", "providers", refresh(null, "Refresh all"), table(["Name", "Type", "Media", "Last refresh", ""], status.media_providers.map((provider) => [
      provider.name, PROVIDER_TYPES[provider.type] ?? provider.type, number(provider.count.toLocaleString()),
      provider.ok === null ? pill("In progress", "") : el("span", {}, pill(provider.ok ? "Done" : "Failed, previous media kept", provider.ok ? "good" : "bad"), el("span", { className: "muted" }, ` ${duration(provider.refreshed_seconds_ago)} ago`)),
      actions(refresh(provider.name, "Refresh")),
    ]), "No provider.")),
    card("TV guides", "tv", null, table(["Name", "Channels", ""], status.xmltv_providers.map((provider) => [provider.name, number(provider.count), actions(refresh(provider.name, "Refresh"))]), "No TV guide.")),
    card("Groups", "groups", null, table(["Name", "Media"], status.groups.map((group) => [group.name, number(group.count.toLocaleString())]), "No enabled group.")),
  ];
}

const listCard = (section, title, plural, iconName, headers, row, empty) => card(plural, iconName, button("Add", "add", async () => editItem(section, title, null), "primary"),
  table([...headers, ""], config[section].map((item) => [...row(item), itemActions(section, title, item, String(item.name ?? item.username))]), empty));

const onOff = (enabled) => pill(enabled ? "Enabled" : "Disabled", enabled ? "good" : "");
const PROVIDER_TYPES = Object.fromEntries(FIELDS.media_providers.find((field) => field.key === "type").options);

async function usersPage() {
  config = await api("/api/config");
  return [listCard("users", "User", "Users of the players", "users", ["Username", "State", "Last day", "Streams", "Groups"], (user) => [
    String(user.username), onOff(user.enable ?? true), user.expiration_date ?? el("span", { className: "muted" }, "Never expires"),
    number((user.max_connections ?? 5) || "Unlimited"), user.groups ? user.groups.join(", ") || "None" : "All"], "No user.")];
}

async function providersPage() {
  config = await api("/api/config");
  return [
    listCard("media_providers", "Provider", "Media providers", "providers", ["Name", "Type", "Address"], (provider) => [provider.name, PROVIDER_TYPES[provider.type] ?? provider.type, provider.uri ?? ""], "No provider."),
    listCard("xmltv_providers", "TV guide", "TV guides", "tv", ["Name", "Address"], (provider) => [provider.name, provider.uri], "No TV guide."),
  ];
}

async function groupsPage() {
  config = await api("/api/config");
  return [listCard("groups", "Group", "Groups", "groups", ["Name", "State", "Category", "Providers"], (group) => [
    group.name, onOff(group.enable ?? false), group.category_name ?? el("span", { className: "muted" }, "Of each media"), (group.media_providers ?? []).join(", ")], "No group.")];
}

// A page that edits settings: cards of fields, one button. settings() gives what to send
const settingsForm = (cards, settings) => [form(el("div", { className: "fields" }, ...cards), settings, "Save", async (values) => {
  await change("/api/config/settings", { settings: values });
  toast("Saved, restart to apply");
  await showPage();
})];

async function thumbnailsPage() {
  config = await api("/api/config");
  const source = buildFields(SETTINGS.source, config.global);
  const tmdb = buildFields(SETTINGS.tmdb, config.tmdb);
  const ages = buildFields(SETTINGS.ages, config.global);
  const cache = buildFields(SETTINGS.cache, config.global);
  const chosen = () => source.get().metadata_source;
  const note = el("p", { className: "muted" });
  const tmdbFields = el("fieldset", {}, el("legend", {}, "TMDB options"), tmdb.element, ages.element);
  const cacheCard = card("Cache", "refresh", null, cache.element);
  const update = () => {
    tmdbFields.hidden = tmdbFields.disabled = chosen() !== "tmdb";
    cacheCard.hidden = chosen() === null;
    note.textContent = { tmdb: "", imdb: "Needs an optional package. Nothing else to set." }[chosen()] ?? "Only the posters given by the providers are shown.";
    note.hidden = !note.textContent;
  };
  source.element.addEventListener("change", update);
  update();
  return settingsForm([card("Source", "thumbnails", null, el("div", { className: "fields" }, source.element, note, tmdbFields)), cacheCard],
    () => ({ global: { ...source.get(), ...cache.get(), age_countries: chosen() === "tmdb" ? ages.get().age_countries : null }, ...(chosen() === "tmdb" ? { tmdb: tmdb.get() } : {}) }));
}

async function downloadsPage() {
  config = await api("/api/config");
  const fields = buildFields(SETTINGS.torrent, config.torrent);
  return settingsForm([card("Torrent client", "downloads", null,
    el("p", { className: "muted" }, "Receives the torrents of the c411 providers that download what is played. They play while they are downloaded when XtreamHub can read its download folder, at the same path. A folder provider watching that folder publishes the finished movies."), fields.element)],
  () => { const values = fields.get(); return { torrent: values.uri ? values : null }; });
}

async function settingsPage() {
  config = await api("/api/config");
  const fields = buildFields(SETTINGS.general, config.global);
  return [...settingsForm([card("General", "settings", null, fields.element)], () => ({ global: fields.get() })),
    card("Restart", "refresh", button("Restart XtreamHub", "refresh", restart),
      el("p", { className: "muted" }, "Cuts the streams for a few seconds and reloads everything."))];
}

async function accountPage() {
  const session = await api("/api/session");
  const input = (label, attributes) => { const element = el("input", { required: true, ...attributes }); return [element, el("label", {}, label, element)]; };
  const [current, currentRow] = input("Current password", { type: "password", autocomplete: "current-password" });
  const [username, usernameRow] = input("Username", { type: "text", autocomplete: "username", value: session.username });
  const [password, passwordRow] = input("New password", { type: "password", autocomplete: "new-password", minLength: 8 });
  const [again, againRow] = input("New password, again", { type: "password", autocomplete: "new-password" });
  passwordRow.append(el("small", {}, "At least 8 characters"));
  return [card("My account", "account", null,
    el("p", { className: "muted" }, "Login of this administration, not of the players. Applied at once: your other browsers are logged out."),
    form(el("div", { className: "fields" }, usernameRow, currentRow, passwordRow, againRow), () => {
      if (password.value !== again.value) throw new Error("The two new passwords differ");
      return { username: username.value, current_password: current.value, password: password.value };
    }, "Change my login", async (values) => {
      await api("/api/account", values);
      toast("Login changed");
      await showApp();
    }))];
}

const PAGES = {
  status: ["Status", statusPage], users: ["Users", usersPage], providers: ["Providers", providersPage], groups: ["Groups", groupsPage],
  thumbnails: ["Thumbnails", thumbnailsPage], downloads: ["Downloads", downloadsPage], settings: ["Settings", settingsPage], account: ["My account", accountPage],
};

// ---------------------------------------------------------------- navigation

let statusTimer;
let shown = 0;  // Drops the answer of a page left before it arrived

async function showPage() {
  clearTimeout(statusTimer);
  const name = location.hash.slice(1) in PAGES ? location.hash.slice(1) : "status";
  const ticket = ++shown;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === `#${name}`) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  }
  try {
    const content = await PAGES[name][1]();
    if (ticket !== shown) return;
    // A refresh of the status must not take the focus away from the button about to be pressed
    const focused = name === "status" && $("#page").contains(document.activeElement) ? [...$("#page").querySelectorAll("button")].indexOf(document.activeElement) : -1;
    $("#page").replaceChildren(...content);
    if (focused >= 0) $("#page").querySelectorAll("button")[focused]?.focus();
    if (name !== "status") await loadStatus();
  } catch (error) {
    if (ticket === shown && error.status !== 401) $("#page").replaceChildren(el("p", { className: "error card" }, error.message));
  }
  if (name === "status" && ticket === shown && !$("#app").hidden) statusTimer = setTimeout(() => { if (!document.hidden) showPage(); }, STATUS_PERIOD_MS);
}

function showLogin() {
  clearTimeout(statusTimer);
  shown++;
  if ($("#dialog").open) closeDialog();
  $("#app").hidden = true;
  $("#login").hidden = false;
  $("#login-form").username.focus();
}

async function showApp() {
  const session = await api("/api/session");
  $("#weak").hidden = !session.weak_password;
  $("#version").textContent = session.version;
  $("#login").hidden = true;
  $("#app").hidden = false;
  await showPage();
}

async function restart() {
  const status = await loadStatus();
  const count = status.streams.length;
  const watching = count ? `${count} stream${count > 1 ? "s" : ""} will be cut (${[...new Set(status.streams.map((stream) => stream.username))].join(", ")}). ` : "Nobody is watching. ";
  confirmDialog("Restart", `${watching}Media are reloaded, and you log in again.`, "Restart", async () => {
    await api("/api/restart", {});
    toast("Restarting...");
    clearTimeout(statusTimer);
    shown++;
    // Back when it answers "log in first": the sessions do not survive a restart
    for (let attempt = 0; attempt < 60; attempt++) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const response = await fetch("/api/session").catch(() => null);
      if (response?.status === 401) { showLogin(); toast("Restarted"); return; }
    }
    throw new Error("The server did not come back, look at its log");
  });
}

$("#logout").prepend(icon("logout"));
for (const banner of document.querySelectorAll(".banner")) banner.prepend(icon("alert"));
$("#nav").append(...Object.entries(PAGES).map(([name, [title]]) => el("a", { href: `#${name}` }, icon(name), el("span", {}, title))));
window.addEventListener("hashchange", showPage);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("#app").hidden && ["", "#status"].includes(location.hash)) showPage(); });
$("#restart-button").addEventListener("click", (event) => run(event.currentTarget, restart));
$("#logout").addEventListener("click", (event) => run(event.currentTarget, async () => { await api("/api/logout", {}); showLogin(); }));
$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const target = event.currentTarget;
  const error = target.querySelector(".error");
  error.textContent = "";
  try {
    await api("/api/login", { username: target.username.value, password: target.password.value });
    target.reset();
    await showApp();
  } catch (e) { error.textContent = e.message; }
});

showApp().catch((error) => { if (error.status !== 401) { showLogin(); toast(error.message); } });
