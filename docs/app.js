// Shows the data that fetch.py saves in data.json.
// Menu text comes from other people's websites, so it is always put on the
// page as plain text (textContent), never as HTML.

const SHOW_FIRST = 12; // longer lists of lines get a "Show more" toggle
const BADGES = { ok: "Checked", problem: "Problem", example: "Example" };
const SIGNS = { added: "+", removed: "−", context: "" };

let data = null;

async function start() {
  try {
    const response = await fetch("data.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    data = await response.json();
  } catch (error) {
    document.getElementById("last-run").textContent =
      "No data yet. It appears after the first check has run.";
    return;
  }

  document.getElementById("last-run").textContent =
    `Last checked ${timeAgo(data.last_run)} (${formatDate(data.last_run, true)})`;
  fillFilter();
  showChanges();
  showRestaurants();
}

// ------------------------------------------------------------ recent changes

function fillFilter() {
  const names = new Set([
    ...(data.restaurants || []).map((r) => r.name),
    ...(data.changes || []).map((c) => c.restaurant),
  ]);
  const select = document.getElementById("filter");
  for (const name of [...names].sort((a, b) => a.localeCompare(b))) {
    select.append(new Option(name, name));
  }
  select.addEventListener("change", showChanges);
}

function showChanges() {
  const box = document.getElementById("changes");
  const chosen = document.getElementById("filter").value;
  const changes = (data.changes || []).filter((c) => !chosen || c.restaurant === chosen);
  box.replaceChildren();

  if (changes.length === 0) {
    box.append(el("p", "empty", chosen ? "No changes for this restaurant yet." : "No menu changes yet."));
    return;
  }
  for (const change of changes) box.append(changeCard(change));
}

function changeCard(change) {
  const card = el("article", "change");
  const head = el("div", "change-head");
  const time = el("time", "", formatDate(change.time));
  time.dateTime = change.time;
  head.append(link(change.restaurant, change.url), time);
  card.append(head);

  if (change.type === "new") {
    card.append(el("p", "note", `Started following. Saved ${change.line_count} lines from the menu page.`));
    return card;
  }
  if (change.type === "pdf_new" || change.type === "pdf_changed") {
    const replaced = change.type === "pdf_changed";
    const note = el("p", replaced ? "pdf-note" : "note",
      replaced ? `New menu PDF: ${change.file}. ` : `Started following the PDF menu (${change.file}). `);
    note.append(link(replaced ? "Open it" : "Open the PDF", change.pdf_url, "pdf-link"));
    card.append(note);
    return card;
  }

  const counts = [];
  if (change.added_count) counts.push(`${change.added_count} new line${change.added_count === 1 ? "" : "s"}`);
  if (change.removed_count) counts.push(`${change.removed_count} gone`);
  card.append(el("p", "counts", counts.join(" · ")));

  // Each part of the change: the line before it (grey), then what went, then what came.
  const lines = [];
  for (const part of change.parts || []) {
    if (part.after) lines.push({ text: part.after, kind: "context" });
    for (const text of part.removed) lines.push({ text, kind: "removed" });
    for (const text of part.added) lines.push({ text, kind: "added" });
  }
  card.append(lineList(lines.slice(0, SHOW_FIRST)));
  if (lines.length > SHOW_FIRST) {
    const more = el("details", "more");
    more.append(el("summary", "", `Show ${lines.length - SHOW_FIRST} more`));
    more.append(lineList(lines.slice(SHOW_FIRST)));
    card.append(more);
  }
  return card;
}

function lineList(lines) {
  const list = el("ul", "lines");
  for (const line of lines) {
    const item = el("li", line.kind);
    const sign = el("span", "sign", SIGNS[line.kind]);
    sign.setAttribute("aria-hidden", "true");
    item.append(sign);
    if (line.kind !== "context") {
      item.append(el("span", "sr-only", line.kind === "added" ? "New: " : "Gone: "));
    }
    item.append(el("span", "text", line.text));
    list.append(item);
  }
  return list;
}

// --------------------------------------------------------------- restaurants

function showRestaurants() {
  const list = document.getElementById("restaurants");
  list.replaceChildren();
  const restaurants = data.restaurants || [];
  if (restaurants.length === 0) {
    list.append(el("li", "restaurant muted", "No restaurants yet. Add some to restaurants.json."));
    return;
  }
  for (const r of restaurants) {
    const item = el("li", `restaurant ${r.state}`);
    const top = el("div", "restaurant-top");
    top.append(link(r.name, r.url), el("span", `badge ${r.state}`, BADGES[r.state] || r.state));
    item.append(top);
    if (r.state !== "example") {
      item.append(el("p", "when", r.last_changed ? `Last change ${timeAgo(r.last_changed)}` : "No changes seen yet"));
    }
    if (r.message) item.append(el("p", "message", r.message));
    list.append(item);
  }
}

// ------------------------------------------------------------------- helpers

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function link(text, url, className = "name") {
  if (!/^https?:\/\//i.test(url || "")) return el("strong", className, text);
  const a = el("a", className, text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}

function formatDate(iso, withTime = false) {
  const options = { day: "numeric", month: "short", year: "numeric" };
  if (withTime) Object.assign(options, { hour: "2-digit", minute: "2-digit" });
  return new Date(iso).toLocaleString("en-GB", options);
}

function timeAgo(iso) {
  const minutes = Math.round((Date.now() - new Date(iso)) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

start();
