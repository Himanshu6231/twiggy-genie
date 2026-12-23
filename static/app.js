const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const icon = (name) => `<i data-icon="${name}"></i>`;
function icons() {
  for (const el of $$("i[data-icon]:not([style])"))
    el.style.setProperty(
      "--icon",
      `url("/static/icons/${el.dataset.icon}.svg")`,
    );
}
const esc = (x) =>
  String(x ?? "").replace(/[<>&"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const cuisines = [
  "North Indian",
  "South Indian",
  "Biryani",
  "Chinese",
  "Healthy",
  "Street Food",
  "Desserts",
  "Seafood",
];
const diets = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-veg",
};
const cities = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"];
let profile,
  cart,
  all = [],
  busy = false,
  speak = false,
  tracker,
  toastTimer,
  category = "",
  token = sessionStorage.token;
const money = (n) => "₹" + Number(n).toLocaleString("en-IN");
const label = (n) => n.replaceAll("_", " ").toLowerCase();
function toast(t) {
  const el = $("dialog[open] .err") || $("#toast");
  el.textContent = t;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4600);
}
async function api(path, body, method, stream = false, signal) {
  const r = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (r.status === 401) {
    sessionStorage.clear();
    location.reload();
    throw Error("Session expired");
  }
  if (!r.ok)
    throw Error(
      (await r.json().catch(() => ({}))).error ||
        "Unable to complete that request.",
    );
  return stream ? r : await r.json();
}
const tool = (name, body = {}) => api("tools/" + name, body);
async function start() {
  icons();
  if (!token) {
    token = (
      await api("eval/token", {
        diet: "veg",
        city: "Bengaluru",
        budget: 500,
        allergens: [],
      })
    ).token;
    sessionStorage.token = token;
  }
  profile = await api("profile");
  $("#location span").textContent = profile.city;
  $("#account span").textContent = sessionStorage.signed
    ? "Account"
    : "Sign in";
  const result = await tool("search_restaurants", { max_matches: 25 });
  all = result.restaurants
    .flatMap((r) => r.matches)
    .sort((a, b) => b.rating - a.rating || a.price - b.price);
  const picks = [];
  const preferred = [
    "paneer butter masala",
    "masala dosa",
    "hakka noodles",
    "biryani",
    "gulab jamun",
    "salad",
    "pani puri",
    "prawn curry",
  ];
  for (const name of preferred) {
    let d =
      all.find((x) => x.name.toLowerCase() === name) ||
      all.find((x) => x.name.toLowerCase().includes(name));
    if (d && !picks.some((x) => x.cuisine === d.cuisine)) picks.push(d);
  }
  $("#picks").innerHTML =
    distinct([...picks, ...all])
      .slice(0, 3)
      .map((d) => card(d))
      .join("") || "<p>No matches within your preferences.</p>";
  const pairs = [
    ["leaf", "Diet", diets[profile.diet]],
    [
      "shield-check",
      "Allergens",
      profile.allergens.map(label).join(", ") || "None set",
    ],
    ["wallet", "Budget", money(profile.budget)],
  ];
  $("#settings").innerHTML =
    `<div class="sectionHead"><h3>Your preferences</h3><button data-act="profile">Edit</button></div>` +
    pairs
      .map(
        ([i, k, v]) =>
          `<div class="row">${icon(i)}${k}<span class="grow"></span><b class="${i === "leaf" ? "green" : ""}">${esc(v)}</b></div>`,
      )
      .join("");
  await refresh(true);
  if (joinCode()) await joinGroup();
}
function distinct(arr) {
  return arr.filter(
    (d, i) =>
      arr.findIndex((x) => x.name.split(" (")[0] === d.name.split(" (")[0]) ===
      i,
  );
}
function picture(d) {
  let n = cuisines.indexOf(d.cuisine);
  if (d.name.includes("Thali")) n = 8;
  return `<span class="photo" style="--pos:${[1, 50, 99][n % 3]}% ${[1, 50, 99][Math.floor(n / 3)]}%"><span class="rating"><span>★</span> ${d.rating.toFixed(1)}</span></span>`;
}
const dietTag = (d) =>
  `<span title="${esc(d.veg_type)}" class="diet ${d.veg_type}"></span>`;
function card(d, quantity = 1) {
  return `<article class="card"><button data-detail="${d.id}" data-quantity="${quantity}" aria-label="Details for ${esc(d.name)}">${picture(d)}</button><div class="cardInfo"><button class="dishName" data-detail="${d.id}" data-quantity="${quantity}">${dietTag(d)}${esc(d.name)}</button><small>${esc(d.restaurant_name)} · ${d.eta_minutes} min</small><div class="row"><b class="grow">${quantity > 1 ? quantity + " × " : ""}${money(d.price)}</b><button class="add" aria-label="Add ${quantity} ${esc(d.name)}" data-add="${d.id}" data-quantity="${quantity}">${icon("plus")}</button></div></div></article>`;
}
const empty = `<div class="empty"><svg viewBox="0 0 140 115" aria-hidden="true">
<circle cx="70" cy="58" r="54" fill="#fff4eb"/>
<g fill="none" stroke="#f58a50" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
<path d="M15 42l-6-2m11-7-3-5m99 61 5 1m-10 7 3 5M109 20v12m-6-6h12M27 83v9m-5-5h10"/>
<g transform="rotate(-7 70 58)"><path fill="#fffaf4" d="M38 42h60l5 51q-34 6-69 0Z"/>
<path fill="#ffd8b9" d="M98 42l10 49-5 2Z"/>
<path d="M53 49V35a15 15 0 0 1 30 0v14M55 68q12 18 26 0M51 50h5m24 0h6"/>
</g></g></svg><h3>Your cart is empty</h3><p>Tell Genie what you’re craving or explore dishes to get started.</p></div>`;
function summary(c, edit = false) {
  return (
    c.items
      .map(
        (d) =>
          `<div class="line"><div class="row"><b class="grow">${edit ? "" : d.quantity + " × "}${esc(d.name)}</b><b>${money(d.subtotal)}</b></div>${edit ? `<div class="qty row"><button aria-label="Decrease quantity" data-qty="${d.id}" data-n="${d.quantity - 1}">${icon(d.quantity === 1 ? "trash-2" : "minus")}</button>${d.quantity}<button aria-label="Increase quantity" data-qty="${d.id}" data-n="${d.quantity + 1}">${icon("plus")}</button></div>` : `<small>Spice ${d.spice_level}/5 · ${esc(d.veg_type)} · ${esc(d.allergens.join(", ") || "No listed allergens")}</small>`}</div>`,
      )
      .join("") +
    `<div class="row total"><b class="grow">Total</b><b>${money(c.total)}</b></div><small>${esc(c.address)}, ${esc(c.city)} · ${c.eta_minutes} min</small>`
  );
}
// Group links are separate from login credentials. The browser keeps the
// invitation in the fragment so a page load never sends it in a request URL.
let sharingUntil = null, pollTimer, checkingGroup = false;
const joinCode = () => location.hash.match(/^#join=([a-zA-Z0-9_-]{43})$/)?.[1];
const shortTime = (seconds) =>
  new Date(seconds * 1000).toLocaleTimeString("en-IN", {hour: "numeric", minute: "2-digit"});

function groupControls() {
  if (!sharingUntil)
    return '<button class="groupLink" data-act="invite">+ Start a group order</button>';
  return `<section class="sharing">
    <strong>Group open until ${shortTime(sharingUntil)}</strong>
    <p>Review cart to end sharing and check the total.</p>
    <div class="row"><button data-act="invite">Share link</button>
    <button data-act="close-group">End sharing</button></div>
    </section>`;
}
function groupStatus(info) {
  sharingUntil = info.expires_at;
  clearInterval(pollTimer);
  if (!sharingUntil) {
    sessionStorage.removeItem("groupLink");
    return;
  }
  pollTimer = setInterval(async () => {
    if (busy || document.hidden || checkingGroup) return;
    checkingGroup = true;
    try {
      const current = await api("group/status");
      if (!busy && (current.revision !== cart.revision || current.expires_at !== sharingUntil)) {
        const changed = current.revision !== cart.revision;
        await refresh();
        if (changed) toast("Group cart updated. Review the new total.");
      }
    } catch (e) {
      toast(e.message);
    } finally {
      checkingGroup = false;
    }
  }, 4000);
}
async function shareGroup() {
  if (checkingGroup) return toast("Checking the group cart. Try again in a moment.");
  let saved = JSON.parse(sessionStorage.groupLink || "null");
  if (!sharingUntil || !saved || saved.expires_at !== sharingUntil) {
    if (sharingUntil && !confirm("Create a new link and disable the previous one?")) return;
    saved = await api("group/open", {revision: cart.revision});
    sessionStorage.groupLink = JSON.stringify(saved);
    $$('#messages [data-ask="Yes"], #messages [data-ask="No"]').forEach(
      (el) => (el.disabled = true),
    );
    groupStatus(saved);
    await refresh();
  }
  const url = location.origin + "/#join=" + saved.invite;
  modal("Invite your friends", `
    <p>Anyone with this link can add dishes from <b>${esc(cart.items[0].restaurant_name)}</b>
    until ${shortTime(saved.expires_at)}. Only you can place the order.</p>
    <label>Private group link<input id="groupURL" readonly value="${esc(url)}"></label>
    <div class="groupActions"><button class="primary" data-act="copy-group">Copy link</button>
    <button class="outline" data-act="close-group">End sharing</button></div>
    <p class="muted">Share privately. Ask friends to check their preferences. Review the final cart to close the link and confirm the total.</p>`);
}
async function joinGroup() {
  const invite = joinCode();
  if (!invite) return;
  modal("Group order", "<p>Getting the shared menu…</p>");
  let data;
  try {
    data = await api("group/menu", {invite});
  } catch (e) {
    modal("Group order", `<p>${esc(e.message)}</p><button class="outline" data-act="leave-group">Back to Genie</button>`);
    return;
  }
  if (invite !== joinCode() || !$("#modal").open) return;
  const menu = data.dishes.map(d => `
    <div class="line row"><div class="grow"><b>${esc(d.name)}</b>
    <small>${money(d.price)} · Spice ${d.spice_level}/5 · ${esc(d.veg_type)}</small>
    <small>${esc(d.allergens.map(label).join(", ") || "No listed allergens")}</small></div>
    <button class="outline" data-act="contribute" data-dish="${d.id}"
      data-version="${data.revision}" aria-label="Add ${esc(d.name)} to group">+ Add</button></div>`).join("");
  modal("Join a group order", `
    <p><b>${esc(data.restaurant)}</b> · ${esc(data.city)}<br>
    Open until ${shortTime(data.expires_at)}. The host reviews and places the order.</p>
    <div class="sharing"><strong>Your filters</strong>
    <p>${esc(diets[profile.diet])} · ${esc(profile.allergens.length ? "Avoid " + profile.allergens.map(label).join(", ") : "No allergens set")}</p>
    <div class="row"><button data-act="profile">Edit preferences</button>
    <button data-act="join-group">Refresh menu</button></div></div>
    <p class="muted">Each tap adds one portion to the host’s cart. Only the host can remove it. Menu labels cannot rule out cross-contact.</p>
    <div class="groupMenu">${menu || "<p>No dishes fit both sets of preferences and the remaining budget.</p>"}</div>
    <button class="link" data-act="leave-group">Back to my cart</button>`);
  $("#modal").scrollTop = 0;
}
async function groupAction(b, act) {
  if (act === "copy-group") {
    const field = $("#groupURL");
    field.select();
    try {
      await navigator.clipboard.writeText(field.value);
      b.textContent = "Copied!";
    } catch {
      b.textContent = "Press ⌘C or Ctrl+C";
    }
    return;
  }
  if (act === "leave-group") {
    history.replaceState(null, "", location.pathname);
    $("#modal").close();
    return;
  }
  busy = true;
  b.disabled = true;
  try {
    if (act === "invite") return await shareGroup();
    if (act === "close-group") {
      await api("group/close", {});
      $("#modal").close();
      await refresh();
      return toast("Sharing ended. Only you can edit the cart.");
    }
    if (act === "join-group") return await joinGroup();
    const added = await api("group/add", {
      invite: joinCode(), revision: Number(b.dataset.version), dish_id: b.dataset.dish,
    });
    modal("Added to the group", `<p>1 × ${esc(added.added)} is in the host’s cart. Your own cart is unchanged.</p>
      <div class="groupActions"><button class="primary" data-act="join-group">Add another</button>
      <button class="outline" data-act="leave-group">Done</button></div>`);
  } catch (e) {
    if (act !== "contribute" || !$("#modal").open) throw e;
    modal("Couldn’t add this dish", `<p>${esc(e.message)}</p>
      <div class="groupActions"><button class="primary" data-act="join-group">Refresh menu</button>
      <button class="outline" data-act="leave-group">Done</button></div>`);
  } finally {
    busy = false;
    b.disabled = false;
  }
}
window.addEventListener("hashchange", () => {
  if (joinCode() && profile) joinGroup().catch(e => toast(e.message));
});

async function refresh(initial = false) {
  if (initial || sharingUntil) groupStatus(await api("group/status"));
  cart = await tool("view_cart");
  const count = cart.items.reduce((a, i) => a + i.quantity, 0);
  $("#bag b").textContent = count;
  $("#cart").innerHTML =
    `<div class="sectionHead"><h2>${icon("shopping-bag")}Your cart</h2><span class="count">${count} item${count === 1 ? "" : "s"}</span></div>` +
    (count
      ? `<p class="muted total">${esc(cart.items[0].restaurant_name)}</p>` +
        groupControls() + summary(cart, true) +
        `<button class="primary" data-ask="Review cart">Review cart ${icon("arrow-right")}</button><button class="muted total" data-ask="Clear cart">Clear cart</button>`
      : empty);
  icons();
}
function modal(title, html) {
  const el = $("#modal");
  el.innerHTML = `<div class="sectionHead"><h2>${esc(title)}</h2><button aria-label="Close" data-act="close">${icon("x")}</button></div>${html}<p class="err" hidden></p>`;
  icons();
  el.showModal();
}
const options = (arr, sel) =>
  arr
    .map(
      (x) =>
        `<option value="${x}" ${sel === x ? "selected" : ""}>${diets[x] || x}</option>`,
    )
    .join("");
function preferences() {
  modal(
    "Your preferences",
    `<form id="profileForm"><div class="row"><label>City<select name="city">${options(cities, profile.city)}</select></label><label>Diet<select name="diet">${options(Object.keys(diets), profile.diet)}</select></label></div>
 <label>Delivery address<input required name="address" maxlength="180" value="${esc(profile.address)}"></label>
 <div class="row"><label>Latitude<input type="number" step="any" name="lat" placeholder="Optional" value="${profile.lat ?? ""}"></label><label>Longitude<input name="lng" placeholder="Optional" type="number" step="any" value="${profile.lng ?? ""}"></label></div>
 <small>Without coordinates, ETA uses the city centre.</small>
 <label>Allergens, comma separated<input name="allergens" placeholder="e.g. peanut, dairy" value="${esc(profile.allergens.join(", "))}"></label><small>Peanut, dairy, egg, tree nut, soy, gluten, shellfish.</small>
 <label>Budget per order (₹)<input required min="1" max="100000" type="number" name="budget" value="${profile.budget}"></label>
 <p>Saving clears the current cart and pending approvals.</p><button class="primary">Save preferences</button></form>`,
  );
}
function account(signup = false) {
  if (sessionStorage.signed)
    return modal(
      "Your account",
      '<p>Keep using your profile, or sign out of this session.</p><button class="outline" data-act="logout">Sign out</button>',
    );
  modal(
    signup ? "Create account" : "Sign in",
    `<p>Guest mode is active. Signing in switches carts.</p><form id="access" data-mode="${signup ? "signup" : "login"}"><label>Email<input required type="email" name="email" autocomplete="email"></label><label>Password<input required type="password" name="password" autocomplete="${signup ? "new-password" : "current-password"}" minlength="8" placeholder="At least 8 characters"></label><button class="primary">${signup ? "Create account" : "Sign in"}</button></form><button class="link" data-act="${signup ? "account" : "signup"}">${signup ? "Already registered? Sign in" : "New to Twiggy? Create account"}</button>`,
  );
}
function show(page) {
  $("#home").hidden = page !== "home";
  $("#other").hidden = page === "home";
  $$("nav button").forEach((b) =>
    b.classList.toggle("active", b.dataset.act === page),
  );
  window.scrollTo(0, 0);
}
function explore() {
  show("explore");
  $("#other").innerHTML =
    `<h1>Explore <em>${esc(profile.city)}</em></h1><input type="search" id="search" placeholder="Find a dish, restaurant or cuisine" aria-label="Search dishes"><div class="chips">${["All", ...cuisines.filter((c) => all.some((d) => d.cuisine === c))].map((c) => `<button data-cat="${c}">${c}</button>`).join("")}</div><div class="grid" id="results"></div>`;
  $("#search").oninput = filter;
  category = "All";
  filter();
}
function filter() {
  const q = $("#search").value.toLowerCase();
  $$("[data-cat]").forEach((b) =>
    b.classList.toggle("active", b.dataset.cat === category),
  );
  const filtered = all.filter(
    (d) =>
      (category === "All" || d.cuisine === category) &&
      [d.name, d.cuisine, d.restaurant_name, d.id].some((v) =>
        v.toLowerCase().includes(q),
      ),
  );
  $("#results").innerHTML =
    distinct(filtered)
      .map((d) => card(d))
      .join("") || "<p>No matching dishes. Try another search.</p>";
  icons();
}
function status(o) {
  return `<div class="row"><h3 class="grow">${esc(o.order_id)}</h3><b class="green">${label(o.status)}</b></div>${summary(o)}${["PLACED", "ACCEPTED", "PREPARING"].includes(o.status) ? `<button class="outline total" data-ask="Cancel order ${o.order_id}">Cancel order</button>` : ""}`;
}
async function orders() {
  show("orders");
  const history = await api("orders");
  $("#other").innerHTML =
    "<h1>Your <em>orders</em></h1>" +
    (history
      .map(
        (o) =>
          `<article class="order" data-order="${o.order_id}">${status(o)}</article>`,
      )
      .join("") || "<p>No orders yet. Your first order will appear here.</p>");
  if (history.length) track(history[0]);
}
async function track(o) {
  if (["CANCELLED", "DELIVERED"].includes(o.status)) return;
  tracker?.abort();
  tracker = new AbortController();
  try {
    const res = await api(
      "orders/" + o.order_id + "/events",
      null,
      "GET",
      true,
      tracker.signal,
    );
    await lines(res, (line) => {
      if (line.startsWith("data: ")) {
        const data = JSON.parse(line.slice(6));
        $$('[data-order="' + data.order_id + '"]').forEach(
          (el) => (el.innerHTML = status(data)),
        );
      }
    });
  } catch (e) {
    if (e.name !== "AbortError")
      toast("Tracking paused. Reopen Orders to refresh.");
  }
}
async function lines(res, onLine) {
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += value;
    const parts = buffer.split("\n");
    buffer = parts.pop();
    for (const line of parts) if (line.trim()) onLine(line);
  }
}
function scrollChat() {
  const el = $("#messages");
  el.scrollTop = el.scrollHeight;
}
async function send(message, dish_id, quantity = 1) {
  if (busy || !message.trim()) return;
  busy = true;
  $("#modal").close();
  show("home");
  $("#thread").hidden = false;
  $("#welcome").hidden = $("#inspire").hidden = $("#starters").hidden = true;
  $(".send").disabled = true;
  $$("#messages [data-ask]")
    .filter((el) => !el.closest("[data-order]"))
    .forEach((el) => (el.disabled = true));
  const log = $("#messages");
  log.insertAdjacentHTML(
    "beforeend",
    `<div class="mine">${esc(message)}</div><div class="reply"><details class="trace"><summary>Checking…</summary><div></div></details><div class="answer"></div><div class="extra"></div></div>`,
  );
  const reply = log.lastElementChild,
    answer = reply.querySelector(".answer"),
    extra = reply.querySelector(".extra");
  const calls = [];
  scrollChat();
  try {
    const response = await api(
      "chat",
      { message, dish_id, quantity, revision: cart.revision },
      "POST",
      true,
    );
    await lines(response, (line) => {
      const e = JSON.parse(line);
      if (e.type === "tool") {
        calls.push(e.name);
        reply.querySelector("summary").textContent = calls
          .map(label)
          .join(" → ");
        reply.querySelector(".trace div").textContent =
          "MCP · " + calls.join(" → ");
      }
      if (e.type === "delta") answer.textContent += e.text;
      if (e.type === "done" || e.type === "error") {
        answer.textContent = e.text;
        reply.querySelector("details").hidden = !calls.length;
        if (e.cart?.items.length)
          extra.innerHTML = `<div class="summary">${summary(e.cart)}<div class="row"><button class="primary" data-ask="Yes">${e.kind === "reconfirm" ? "Confirm again" : "Yes, place order"}</button><button class="outline" data-ask="No">No thanks</button></div></div>`;
        if (e.choices)
          extra.innerHTML =
            '<div class="grid">' +
            e.choices.map((x) => card(x, e.quantity || 1)).join("") +
            "</div>";
        if (e.order) {
          extra.innerHTML = `<div class="order" data-order="${e.order.order_id}">${status(e.order)}</div>`;
          track(e.order);
        }
        if (speak && window.speechSynthesis) {
          const speech = new SpeechSynthesisUtterance(e.text);
          speech.lang = "en-IN";
          speechSynthesis.speak(speech);
        }
        icons();
      }
      scrollChat();
    });
  } catch (e) {
    answer.textContent = e.message;
  } finally {
    try {
      await refresh();
      scrollChat();
    } finally {
      busy = false;
      $(".send").disabled = false;
    }
  }
}
function mic() {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech)
    return toast("Voice input needs a browser with speech recognition.");
  const s = new Speech();
  s.lang = "en-IN";
  s.onresult = (e) => {
    $("#prompt").value = e.results[0][0].transcript;
    $("#prompt").focus();
  };
  s.onerror = () =>
    toast("Voice unavailable. Allow microphone access or use text.");
  s.onend = () => $('[data-act="mic"]').classList.remove("active");
  s.start();
  $('[data-act="mic"]').classList.add("active");
}
document.addEventListener("click", async (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  const { act, ask, add, qty, n, detail, cat } = b.dataset;
  try {
    if (act === "close") return $("#modal").close();
    // Keep the user gesture for the browser speech and permission prompts.
    // Other controls need the initial profile, token and cart revision.
    if (!cart && act !== "mic" && act !== "audio") await initialLoad;
    if (busy && (act || ask || add || qty))
      return toast("Please wait for Genie to finish.");
    if (["invite", "join-group", "contribute", "copy-group", "close-group", "leave-group"].includes(act))
      return await groupAction(b, act);
    if (ask) return await send(ask);
    if (add) {
      const amount = Number(b.dataset.quantity || 1);
      return await send(
        "Add " + amount + " × " + all.find((d) => d.id === add).name,
        add,
        amount,
      );
    }
    if (detail) {
      const d = all.find((x) => x.id === detail);
      modal(
        d.name,
        `${picture(d)}<h3>${esc(d.restaurant_name)} · ${money(d.price)}</h3><p>${esc(d.cuisine)} · ${d.eta_minutes} min · Spice ${d.spice_level}/5</p><p>${dietTag(d)} ${esc(d.veg_type)} ${d.jain_friendly ? "· Jain friendly" : ""}</p><p>Listed allergens — ${esc(d.allergens.join(", ") || "None")}</p><p class="muted">Cuisine photo for illustration. Simulated delivery.</p><button class="primary" data-add="${d.id}" data-quantity="${b.dataset.quantity || 1}">Add to cart</button>`,
      );
      return;
    }
    if (qty) {
      await send(+n ? "Set " + qty + " to " + n : "Remove " + qty);
      return;
    }
    if (cat) {
      category = cat;
      filter();
    }
    if (act === "account" || act === "signup") account(act === "signup");
    if (act === "profile") preferences();
    if (act === "logout") {
      await api("logout", {});
      sessionStorage.clear();
      location.reload();
    }
    if (act === "bag") $("#cart").scrollIntoView({ behavior: "smooth" });
    if (act === "home") show("home");
    if (act === "new") {
      if (cart.items.length && !confirm("Clear your cart and start over?")) return;
      // Also clear any pending suggestions and meal filters in an empty cart.
      await tool("add_to_cart", {
        dish_id: "",
        action: "clear",
        expected_revision: cart.revision,
      });
      location.reload();
    }
    if (act === "explore") explore();
    if (act === "orders") await orders();
    if (act === "surprise") {
      const hour = Number(
        new Intl.DateTimeFormat("en-GB", {
          hour: "numeric",
          hourCycle: "h23",
          timeZone: "Asia/Kolkata",
        }).format(),
      );
      await send(
        hour < 11
          ? "Suggest a light breakfast"
          : hour < 16
            ? "Suggest lunch"
            : hour < 19
              ? "Suggest a snack under ₹250"
              : "Suggest dinner",
      );
    }
    if (act === "mic") mic();
    if (act === "audio") {
      if (!window.speechSynthesis) return toast("Voice output unavailable.");
      speak = !speak;
      speechSynthesis.cancel();
      b.classList.toggle("active", speak);
      b.innerHTML = icon(speak ? "volume-2" : "volume-x");
      icons();
      toast(speak ? "Voice replies on" : "Voice replies off");
    }
  } catch (e) {
    toast(e.message);
  }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target,
    data = Object.fromEntries(new FormData(form));
  try {
    if (form.id === "composer") {
      if (!cart) await initialLoad;
      if (busy) return;
      const text = $("#prompt").value.trim();
      $("#prompt").value = "";
      await send(text);
    }
    if (form.id === "access") {
      if (form.dataset.mode === "signup") data.profile = profile;
      const result = await api(form.dataset.mode, data);
      sessionStorage.token = result.token;
      sessionStorage.signed = "1";
      location.reload();
    }
    if (form.id === "profileForm") {
      data.allergens = data.allergens
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      for (const k of ["lat", "lng", "budget"])
        data[k] = data[k] ? Number(data[k]) : null;
      await api("profile", data, "PUT");
      location.reload();
    }
  } catch (e) {
    toast(e.message);
  }
});
$("#prompt").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
};
const initialLoad = start();
initialLoad.catch((e) => toast(e.message));
