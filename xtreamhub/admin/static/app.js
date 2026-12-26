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
const card = (title, tools, ...content) => el("section", { className: "card" }, el("div", { className: "bar" }, el("h2", {}, title), tools), ...content);

function button(label, action, className = "") {
  const element = el("button", { type: "button", className }, label);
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
        el("div", { className: "buttons" }, el("button", { type: "button", className: "danger", onclick: () => { channels.splice(channels.indexOf(item), 1); block.remove(); } }, "Remove channel")));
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

const GROUPED = new Set(["choices", "restriction", "filter", "types", "order", "channels", "password"]);  // Several inputs: not inside one <label>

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
    { key: "query", label: "Search parameters", type: "query", help: "key=value, one per line", when: (value) => value("type") === "c411" },
    { key: "refresh_period_seconds", label: "Refresh every (seconds)", type: "number", min: 1, help: "86400: once a day" },
    { key: "max_connection_count", label: "Connections the provider allows", type: "number", min: 0, help: "0: no limit", when: (value) => ["xtreamcode", "m3u"].includes(value("type")) },
    { key: "filter_name", label: "Filter on the name", type: "filter", help: REGEX_HELP, collapsed: true },
  ],
  xmltv_providers: [
    { key: "name", label: "Name", type: "text", required: true },
    { key: "type", label: "Type", type: "select", options: [["xtreamcode", "Xtream Codes"]] },
    { key: "uri", label: "Address", type: "text", required: true },
    { key: "username", label: "Provider username", type: "text", required: true },
    { key: "password", label: "Provider password", type: "password", required: true },
    { key: "refresh_period_seconds", label: "Refresh every (seconds)", type: "number", min: 1 },
    { key: "override_timezone_seconds", label: "Force the timezone (seconds from UTC)", type: "number", help: "Empty: the one of the guide. 7200: UTC+2" },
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
    { key: "verify_alive_seconds", label: "Test the streams every (seconds)", type: "number", min: 0, help: "0: never", when: (value) => value("mode") === "channels" },
  ],
};

const SETTINGS = {
  global: [
    { key: "movie_parser", label: "Thumbnails and synopsis from", type: "select", options: [["", "Nowhere"], ["tmdb", "TMDB"], ["allocine", "Allociné"], ["imdb", "IMDb"]], default: "" },
    { key: "timezone_seconds", label: "Timezone (seconds from UTC)", type: "number", help: "3600: UTC+1, 7200: UTC+2" },
    { key: "refresh_category", label: "Category of the \"Refresh\" movie", type: "text", help: "Playing this movie reloads everything. Empty: not published" },
    { key: "cache_expiration_seconds", label: "Keep thumbnails for (seconds)", type: "number", min: 0, help: "2592000: 30 days" },
    { key: "cache_miss_expiration_seconds", label: "Search again a title not found after (seconds)", type: "number", min: 0, help: "86400: 1 day" },
  ],
  tmdb: [
    { key: "api_key", label: "API key", type: "password" },
    { key: "language", label: "Language", type: "text", placeholder: "en-US" },
    { key: "thumb_size", label: "Thumbnail size", type: "select", options: ["w92", "w154", "w185", "w342", "w500", "original"].map((size) => [size, size]), default: "w500" },
    { key: "backdrop_size", label: "Background size", type: "select", options: ["w300", "w780", "w1280", "original"].map((size) => [size, size]), default: "w1280" },
  ],
  qbittorrent: [
    { key: "uri", label: "Address", type: "text", help: "Empty: qBittorrent is not used" },
    { key: "username", label: "Username", type: "text", help: "Empty: no login needed from this host" },
    { key: "password", label: "Password", type: "password" },
    { key: "save_path", label: "Download folder", type: "text", help: "As qBittorrent sees it" },
    { key: "category", label: "Category", type: "text", placeholder: "xtreamhub" },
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
  button("Edit", async () => editItem(section, title, item)),
  button("Delete", async () => deleteItem(section, name), "danger"));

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

async function statusPage() {
  const status = await loadStatus();
  const now = Date.now() / 1000;
  const refresh = (name, label) => button(label, async () => { await api("/api/providers/refresh", { name }); toast("Refresh started"); });
  return [
    card(`Watching now (${status.streams.length})`, null, table(["User", "Media", "Address", "Player", "Since", "Sent", ""], status.streams.map((stream) => [
      stream.username, stream.media ?? "Unknown", stream.client_ip, el("span", { className: "muted" }, stream.user_agent ?? ""),
      number(duration(now - stream.started)), number(bytes(stream.bytes_sent)),
      actions(
        button("Disconnect", async () => { await api("/api/streams/disconnect", { stream_id: stream.stream_id }); toast("Disconnected, refused for one minute"); await showPage(); }),
        button("Disable user", async () => disableUser(stream.username), "danger")),
    ]), "Nobody is watching.")),
    card("Providers", refresh(null, "Refresh all"), table(["Name", "Type", "Media", "Last refresh", ""], status.media_providers.map((provider) => [
      provider.name, provider.type, number(provider.count),
      provider.ok === null ? el("span", { className: "muted" }, "In progress") : el("span", { className: provider.ok ? "good" : "bad" }, `${provider.ok ? "Done" : "Failed, previous media kept"}, ${duration(provider.refreshed_seconds_ago)} ago`),
      actions(refresh(provider.name, "Refresh")),
    ]), "No provider.")),
    card("TV guides", null, table(["Name", "Channels", ""], status.xmltv_providers.map((provider) => [provider.name, number(provider.count), actions(refresh(provider.name, "Refresh"))]), "No TV guide.")),
    card("Groups", null, table(["Name", "Media"], status.groups.map((group) => [group.name, number(group.count)]), "No enabled group.")),
  ];
}

const listCard = (section, title, plural, headers, row, empty) => card(plural, button("Add", async () => editItem(section, title, null), "primary"),
  table([...headers, ""], config[section].map((item) => [...row(item), itemActions(section, title, item, String(item.name ?? item.username))]), empty));

const onOff = (enabled) => el("span", { className: enabled ? "good" : "muted" }, enabled ? "Enabled" : "Disabled");

async function usersPage() {
  config = await api("/api/config");
  return [listCard("users", "User", "Users of the players", ["Username", "State", "Last day", "Streams", "Groups"], (user) => [
    String(user.username), onOff(user.enable ?? true), user.expiration_date ?? el("span", { className: "muted" }, "Never expires"),
    number((user.max_connections ?? 5) || "Unlimited"), user.groups ? user.groups.join(", ") || "None" : "All"], "No user.")];
}

async function providersPage() {
  config = await api("/api/config");
  return [
    listCard("media_providers", "Provider", "Media providers", ["Name", "Type", "Address"], (provider) => [provider.name, provider.type, provider.uri ?? ""], "No provider."),
    listCard("xmltv_providers", "TV guide", "TV guides", ["Name", "Address"], (provider) => [provider.name, provider.uri], "No TV guide."),
  ];
}

async function groupsPage() {
  config = await api("/api/config");
  return [listCard("groups", "Group", "Groups", ["Name", "State", "Category", "Providers"], (group) => [
    group.name, onOff(group.enable ?? false), group.category_name ?? el("span", { className: "muted" }, "Of each media"), (group.media_providers ?? []).join(", ")], "No group.")];
}

async function settingsPage() {
  config = await api("/api/config");
  const parts = Object.fromEntries(Object.entries(SETTINGS).map(([name, fields]) => [name, buildFields(fields, config[name])]));
  const section = (title, name) => el("section", { className: "card" }, el("div", { className: "bar" }, el("h2", {}, title)), parts[name].element);
  const content = el("div", { className: "fields" }, section("General", "global"), section("TMDB", "tmdb"), section("qBittorrent", "qbittorrent"));
  const get = () => {
    const settings = Object.fromEntries(Object.entries(parts).map(([name, fields]) => [name, fields.get()]));
    if (!settings.qbittorrent.uri) settings.qbittorrent = null;
    if (!settings.tmdb.api_key) delete settings.tmdb;  // Not used: do not create an empty section
    return settings;
  };
  return [form(content, get, "Save settings", async (settings) => {
    await change("/api/config/settings", { settings });
    toast("Saved, restart to apply");
    await showPage();
  })];
}

const PAGES = { status: ["Status", statusPage], users: ["Users", usersPage], providers: ["Providers", providersPage], groups: ["Groups", groupsPage], settings: ["Settings", settingsPage] };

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

function showApp() {
  $("#login").hidden = true;
  $("#app").hidden = false;
  return showPage();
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

$("#nav").append(...Object.entries(PAGES).map(([name, [title]]) => el("a", { href: `#${name}` }, title)));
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

api("/api/session").then(showApp, (error) => { if (error.status !== 401) { showLogin(); toast(error.message); } });
