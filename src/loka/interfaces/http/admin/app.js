// idia dashboard. Member text is only ever set with textContent, never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const kid of kids) node.append(kid instanceof Node ? kid : document.createTextNode(kid ?? ""));
  return node;
};
const when = (iso) =>
  iso ? new Date(iso).toLocaleString("fr-FR", { timeZone: "Africa/Douala", dateStyle: "short", timeStyle: "short" }) : "";

function toast(text) {
  const t = $("toast");
  t.textContent = text;
  t.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), 5000);
}

async function api(path, body) {
  const options = body === undefined
    ? { credentials: "same-origin" }
    : { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Idia": "1" }, body: JSON.stringify(body) };
  const response = await fetch("/admin/api/" + path, options);
  if (response.status === 401 && path !== "login") { showLogin(); throw new Error("connexion requise"); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "erreur " + response.status);
  return data;
}

// --- login ---------------------------------------------------------------
function showLogin() { $("app").classList.add("hidden"); $("login").classList.remove("hidden"); }
function showApp() { $("login").classList.add("hidden"); $("app").classList.remove("hidden"); open("overview"); loadAi(); }

$("ask").onclick = async () => {
  try { $("loginmsg").textContent = (await api("code", { phone: $("phone").value })).message; }
  catch (e) { $("loginmsg").textContent = e.message; }
};
$("enter").onclick = async () => {
  try { await api("login", { phone: $("phone").value, code: $("code").value }); showApp(); }
  catch (e) { $("loginmsg").textContent = e.message; }
};
$("logout").onclick = async () => { await api("logout", {}).catch(() => {}); showLogin(); };

// --- tabs ----------------------------------------------------------------
const loaders = { overview: loadOverview, holds: async () => { closeThread(); await loadHolds(); }, payments: loadPayments, services: loadServices, blocked: loadBlocked };
function open(tab) {
  for (const b of document.querySelectorAll("nav button")) b.classList.toggle("on", b.dataset.tab === tab);
  for (const name of Object.keys(loaders)) $(name).classList.toggle("hidden", name !== tab);
  loaders[tab]().catch((e) => toast(e.message));
}
for (const b of document.querySelectorAll("nav button")) b.onclick = () => open(b.dataset.tab);

// --- overview ------------------------------------------------------------
const LABELS = {
  inscrits: "Inscrits", nouveaux_24h: "Nouveaux en 24 h", profils_rencontre_actifs: "Profils Rencontre actifs",
  ont_ecrit_aujourdhui: "Ont écrit aujourd'hui", recus_aujourdhui: "Messages reçus aujourd'hui",
  envoyes_aujourdhui: "Messages envoyés aujourd'hui", deblocages_payes: "Déblocages payés", en_attente: "En attente",
};
async function loadOverview() {
  const data = await api("overview");
  const grid = el("div", { class: "grid" });
  for (const [key, label] of Object.entries(LABELS))
    grid.append(el("div", { class: "tile" }, el("div", { class: "n" }, String(data[key] ?? "–")), el("div", { class: "l" }, label)));
  $("overview").replaceChildren(grid);
}

// --- IA indisponible -----------------------------------------------------
// Shown while the worker keeps the members' messages because the AI fails.
async function loadAi() {
  const box = $("aibanner");
  let state;
  try { state = await api("ai"); } catch { return; }
  if (!state.down_since) { box.classList.add("hidden"); return; }
  const restore = el("button", { class: "act danger", onclick: async () => {
    restore.disabled = true;
    restore.textContent = "Test de l'IA…";
    try { toast((await api("ai/restore", {})).message); } catch (e) { toast(e.message); }
    await loadAi();
  } }, "IA rétablie");
  box.replaceChildren(
    el("b", {}, "IA indisponible depuis " + when(state.down_since) + " · " +
      state.waiting_messages + " message(s) de " + state.waiting_members + " membre(s) en attente"),
    restore);
  box.classList.remove("hidden");
}
setInterval(() => { if (!$("app").classList.contains("hidden")) loadAi(); }, 30000);

// --- conversations -------------------------------------------------------
let current = null;
async function loadHolds() {
  const rows = await api("holds");
  const body = $("holdlist");
  body.replaceChildren();
  if (!rows.length) body.append(el("tr", {}, el("td", { class: "mute" }, "Personne en attente.")));
  for (const h of rows)
    body.append(el("tr", { class: "pick", onclick: () => openThread(h) },
      el("td", {}, el("b", {}, h.phone), el("br"), el("span", { class: "mute" }, h.incident + " · " + when(h.since))),
      el("td", {}, el("span", { class: "pill " + (h.signal === "manual" ? "manual" : "") }, h.signal === "manual" ? "manuel" : h.signal))));
}

const split = () => document.querySelector("#holds .split");
function closeThread() {
  split().classList.remove("reading");
  $("threadbox").replaceChildren(el("p", { class: "mute" }, "Choisis une conversation."));
}

async function openThread(hold) {
  current = hold;
  split().classList.add("reading");
  const data = await api("thread?phone=" + encodeURIComponent(hold.phone));
  const chat = el("div", { class: "chat" });
  for (const line of data.lines)
    chat.append(el("div", { class: "msg " + line.who }, line.text, el("small", {}, line.who + " · " + when(line.at))));
  const words = el("textarea", { placeholder: "Ton message pour le membre (il part tel quel)" });
  const send = async (text) => {
    try { toast((await api("command", { incident: hold.incident, words: text })).message); await loadHolds(); }
    catch (e) { toast(e.message); }
  };
  $("threadbox").replaceChildren(
    el("button", { class: "act ghost back", onclick: closeThread }, "← Retour à la liste"),
    el("h3", {}, (data.name ? data.name + " · " : "") + hold.phone),
    el("p", { class: "mute" }, hold.incident + " · " + hold.signal + (hold.note ? " · consigne : " + hold.note : "")),
    hold.withheld ? el("p", { class: "mute" }, "Réponse retenue : " + hold.withheld) : "",
    chat, words,
    el("div", { class: "row", style: "margin-top:8px" },
      el("button", { class: "act", onclick: async () => { if (words.value.trim()) { await send(words.value); openThread(current); } } }, "Envoyer (je prends la main)"),
      el("button", { class: "act ghost", onclick: async () => { if (confirm("Rendre la main à idia pour " + hold.phone + " ?")) { await send("fin"); closeThread(); toast("Rendu à idia."); } } }, "Rendre la main à idia")));
  chat.scrollTop = chat.scrollHeight;
}

$("take").onclick = async () => {
  try { toast((await api("take", { phone: $("takephone").value })).message); await loadHolds(); }
  catch (e) { toast(e.message); }
};

// --- payments ------------------------------------------------------------
const PURPOSE = { DATING: "Rencontre", DATING_PLUS: "Pack messages", FOUND: "Objets trouvés", HOUSING: "Logement" };
async function loadPayments() {
  const data = await api("payments");
  const operators = el("div", { class: "card" }, el("h3", {}, "Opérateurs"));
  for (const op of ["ORANGE", "MTN"]) {
    const down = data.down.includes(op);
    const waiting = data.waiting[op] || [];
    operators.append(el("div", { class: "row", style: "margin:8px 0" },
      el("b", {}, op === "ORANGE" ? "Orange Money" : "MTN Mobile Money"),
      el("span", { class: "pill " + (down ? "FAILED" : "PAID") }, down ? "indisponible" : "disponible"),
      el("button", { class: "act " + (down ? "" : "danger"), onclick: async () => {
        if (!confirm((down ? "Rétablir " : "Couper ") + op + " ?")) return;
        await api("operator", { operator: op, down: !down }); loadPayments();
      } }, down ? "Rétablir" : "Couper"),
      el("span", { class: "mute" }, waiting.length + " en attente")));
    if (waiting.length) {
      const list = el("ul", {});
      for (const w of waiting) list.append(el("li", {}, w.phone + " " + (w.name || "")));
      operators.append(list, el("button", { class: "act ghost", onclick: async () => {
        if (!confirm("Tous prévenus ? La liste " + op + " sera vidée.")) return;
        await api("operator/forget", { operator: op }); loadPayments();
      } }, "Tous prévenus : vider la liste"));
    }
  }
  const table = el("table", { class: "stack" }, el("thead", {}, el("tr", {}, ...["Quand", "Membre", "Pour", "Montant", "Statut", "Référence"].map((h) => el("th", {}, h)))));
  const body = el("tbody");
  for (const u of data.unlocks)
    body.append(el("tr", {}, el("td", {}, el("b", {}, when(u.at))), el("td", { "data-l": "Membre" }, (u.name || "") + " " + u.phone),
      el("td", { "data-l": "Pour" }, PURPOSE[u.purpose] || u.purpose), el("td", { "data-l": "Montant" }, u.amount + " FCFA"),
      el("td", { "data-l": "Statut" }, el("span", { class: "pill " + u.status }, u.status)), el("td", { class: "mute", "data-l": "Réf." }, u.reference)));
  if (!data.unlocks.length) body.append(el("tr", {}, el("td", { class: "mute" }, "Aucun paiement.")));
  table.append(body);
  $("payments").replaceChildren(operators, el("div", { class: "card" }, el("h3", {}, "Paiements"), table));
}

// --- services ------------------------------------------------------------
async function loadServices() {
  const rows = await api("services");
  const body = el("tbody");
  for (const s of rows)
    body.append(el("tr", {}, el("td", {}, el("b", {}, s.name), el("br"), el("span", { class: "mute" }, s.key + " · " + s.kind)),
      el("td", {}, el("span", { class: "pill " + (s.active ? "PAID" : "") }, s.active ? "allumé" : "éteint")),
      el("td", {}, el("button", { class: "act " + (s.active ? "ghost" : ""), onclick: async () => {
        if (!confirm((s.active ? "Éteindre " : "Allumer ") + s.name + " ?")) return;
        await api("service", { key: s.key, active: !s.active }); loadServices();
      } }, s.active ? "Éteindre" : "Allumer"))));
  $("services").replaceChildren(el("div", { class: "card" }, el("h3", {}, "Services"), el("table", { class: "stack" }, body)));
}

// --- blocked -------------------------------------------------------------
async function loadBlocked() {
  const rows = await api("blocked");
  const act = async (path, body) => {
    try { toast((await api(path, body)).message); await loadBlocked(); } catch (e) { toast(e.message); }
  };
  const phone = el("input", { placeholder: "Numéro : 6XX XX XX XX" });
  const reason = el("input", { placeholder: "Raison" });
  const body = el("tbody");
  for (const b of rows)
    body.append(el("tr", {}, el("td", {}, el("b", {}, b.name || "Sans nom"), el("br"), el("span", { class: "mute" }, b.phone)),
      el("td", { "data-l": "Raison" }, b.reason || "–"), el("td", { class: "mute", "data-l": "Depuis" }, when(b.at)),
      el("td", {}, el("button", { class: "act ghost", onclick: () => {
        if (confirm("Débloquer " + b.phone + " ?")) act("unblock", { phone: b.phone });
      } }, "Débloquer"))));
  if (!rows.length) body.append(el("tr", {}, el("td", { class: "mute" }, "Personne n'est bloqué.")));
  $("blocked").replaceChildren(
    el("div", { class: "card" }, el("h3", {}, "Bloquer l'accès aux rencontres"), el("div", { class: "row" }, phone, reason,
      el("button", { class: "act danger", onclick: () => {
        if (phone.value.trim() && confirm("Bloquer " + phone.value + " ?")) act("block", { phone: phone.value, reason: reason.value });
      } }, "Bloquer"))),
    el("div", { class: "card" }, el("h3", {}, "Bloqués"), el("table", { class: "stack" }, body)));
}

// --- start ---------------------------------------------------------------
api("overview").then(showApp).catch(() => showLogin());
