/* Salon Reminder Mini App: demo.
 * Runs on sample data in the browser. No server: nothing is sent to the bot,
 * and bookings live only in this device's storage. */
(function () {
  "use strict";

  // ---------- sample data ----------
  var SALON = { name: "Demo Salon", city: "Yerevan", open: 10 * 60, close: 20 * 60, closedDay: 0 }; // Sunday closed
  var SERVICES = [
    { id: "s1", cat: "Hair", name: "Women's haircut", dur: 45, price: 28 },
    { id: "s2", cat: "Hair", name: "Men's haircut", dur: 30, price: 18 },
    { id: "s3", cat: "Hair", name: "Colour and toning", dur: 120, price: 85 },
    { id: "s4", cat: "Hair", name: "Blow-dry and styling", dur: 45, price: 22 },
    { id: "s5", cat: "Nails", name: "Gel manicure", dur: 60, price: 25 },
    { id: "s6", cat: "Nails", name: "Pedicure", dur: 60, price: 30 },
    { id: "s7", cat: "Brows", name: "Brow shaping", dur: 30, price: 15 },
    { id: "s8", cat: "Brows", name: "Brow tint", dur: 30, price: 12 },
    { id: "s9", cat: "Care", name: "Hair spa ritual", dur: 60, price: 40 },
    { id: "s10", cat: "Care", name: "Scalp treatment", dur: 45, price: 35 }
  ];
  var CATS = ["All", "Hair", "Nails", "Brows", "Care"];
  var NAMES = ["Mariam A.", "Davit K.", "Lilit S.", "Anna P.", "Narek H.", "Sona M.", "Ani G.", "Tigran V.",
               "Gayane B.", "Hayk M.", "Elen T.", "Armen D.", "Nare L.", "Karine Z.", "Aram S.", "Lusine R."];
  var SLOT_STEP = 30;
  var DAYS_AHEAD = 14;
  var STORE_KEY = "salon-demo-v1";

  // ---------- helpers ----------
  function $(sel) { return document.querySelector(sel); }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function hm(min) { return pad(Math.floor(min / 60)) + ":" + pad(min % 60); }
  function dur(m) {
    if (m < 60) return m + " min";
    return Math.floor(m / 60) + " h" + (m % 60 ? " " + (m % 60) + " min" : "");
  }
  function money(n) { return "$" + n; }
  function iso(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function fromIso(s) { var p = s.split("-"); return new Date(+p[0], p[1] - 1, +p[2]); }
  function addDays(s, n) { var d = fromIso(s); d.setDate(d.getDate() + n); return iso(d); }
  var WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  var MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  function fmtDay(s) { var d = fromIso(s); return WD[d.getDay()] + " " + d.getDate() + " " + MO[d.getMonth()]; }
  function today() { return iso(new Date()); }
  function nowMin() { var d = new Date(); return d.getHours() * 60 + d.getMinutes(); }
  function isClosed(s) { return fromIso(s).getDay() === SALON.closedDay; }
  function svc(id) { for (var i = 0; i < SERVICES.length; i++) if (SERVICES[i].id === id) return SERVICES[i]; return null; }
  function dayWord(s) {
    if (s === today()) return "Today";
    if (s === addDays(today(), 1)) return "Tomorrow";
    return fmtDay(s);
  }

  // Seeded random, so each date always shows the same sample bookings.
  function rng(seedText) {
    var h = 2166136261;
    for (var i = 0; i < seedText.length; i++) { h ^= seedText.charCodeAt(i); h = Math.imul(h, 16777619); }
    return function () {
      h += 0x6D2B79F5; var t = h;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // ---------- storage ----------
  var store = load();
  function blankStore() {
    var first = firstOpenDay(addDays(today(), 3));
    return {
      mine: [{ id: "m-sample", day: first, start: 11 * 60, svc: "s7", client: "You", note: "", status: "confirmed", mine: true }],
      added: [],
      edits: {}
    };
  }
  function load() {
    try {
      var raw = window.localStorage.getItem(STORE_KEY);
      if (raw) {
        var s = JSON.parse(raw);
        if (s && s.mine && s.added && s.edits) return s;
      }
    } catch (e) { /* storage blocked: keep everything in memory */ }
    return blankStore();
  }
  function save() {
    try { window.localStorage.setItem(STORE_KEY, JSON.stringify(store)); } catch (e) { /* in memory only */ }
  }
  function firstOpenDay(s) { while (isClosed(s)) s = addDays(s, 1); return s; }

  // ---------- bookings ----------
  var genCache = {};
  function generated(day) {
    if (genCache[day]) return genCache[day];
    var out = [];
    if (!isClosed(day)) {
      var r = rng("salon:" + day), t = SALON.open, i = 0, isToday = day === today(), now = nowMin();
      var names = NAMES.slice();
      while (t < SALON.close - 30) {
        if (r() < 0.42) {
          var s = SERVICES[Math.floor(r() * SERVICES.length)];
          if (t + s.dur > SALON.close) { t += SLOT_STEP; continue; }
          var roll = r(), status = roll < 0.72 ? "confirmed" : roll < 0.9 ? "waiting" : "cancelled";
          if (isToday && t + s.dur <= now && status === "waiting") status = "confirmed";
          var pick = Math.floor(r() * names.length);
          out.push({ id: "g-" + day + "-" + i, day: day, start: t, svc: s.id,
                     client: names.splice(pick, 1)[0], status: status });
          i++;
          t += Math.ceil(s.dur / 15) * 15 + [15, 30, 30, 60][Math.floor(r() * 4)];
        } else {
          t += SLOT_STEP;
        }
      }
    }
    genCache[day] = out;
    return out;
  }
  function bookingsFor(day) {
    var list = generated(day).map(function (b) {
      var st = store.edits[b.id];
      return st ? Object.assign({}, b, { status: st }) : b;
    });
    store.mine.concat(store.added).forEach(function (b) { if (b.day === day) list.push(b); });
    return list.sort(function (a, b) { return a.start - b.start; });
  }
  function findBooking(id) {
    var all = store.mine.concat(store.added);
    for (var i = 0; i < all.length; i++) if (all[i].id === id) return all[i];
    var day = id.slice(2, 12);
    var g = bookingsFor(day);
    for (var j = 0; j < g.length; j++) if (g[j].id === id) return g[j];
    return null;
  }
  function setStatus(id, status) {
    var own = store.mine.concat(store.added).filter(function (b) { return b.id === id; })[0];
    if (own) own.status = status; else store.edits[id] = status;
    save();
  }
  function isFree(day, start, length, ignoreId) {
    var end = start + length;
    return bookingsFor(day).every(function (b) {
      if (b.status === "cancelled" || b.id === ignoreId) return true;
      var bs = b.start, be = b.start + svc(b.svc).dur;
      return end <= bs || start >= be;
    });
  }
  function slotsFor(day, service, ignoreId) {
    var out = [];
    if (isClosed(day)) return out;
    var earliest = day === today() ? nowMin() + 15 : -1;
    for (var t = SALON.open; t + service.dur <= SALON.close; t += SLOT_STEP) {
      if (t <= earliest) continue;
      out.push({ start: t, free: isFree(day, t, service.dur, ignoreId) });
    }
    return out;
  }
  // The first open day, from `from` on, that still has a free time for this service.
  function firstFreeDay(from, service, ignoreId) {
    var d = firstOpenDay(from);
    for (var i = 0; i < DAYS_AHEAD; i++) {
      if (!isClosed(d) && slotsFor(d, service, ignoreId).some(function (x) { return x.free; })) return d;
      d = addDays(d, 1);
    }
    return firstOpenDay(from);
  }
  function newId(prefix) { return prefix + "-" + Date.now().toString(36) + Math.floor(Math.random() * 1e4).toString(36); }

  // ---------- Telegram ----------
  var tg = window.Telegram && window.Telegram.WebApp;
  var inTelegram = !!(tg && tg.platform && tg.platform !== "unknown");
  function haptic(kind) {
    if (!inTelegram || !tg.HapticFeedback) return;
    try {
      if (kind === "select") tg.HapticFeedback.selectionChanged();
      else tg.HapticFeedback.notificationOccurred(kind);
    } catch (e) {}
  }
  function userName() {
    try { var u = tg.initDataUnsafe.user; if (u && u.first_name) return u.first_name; } catch (e) {}
    return "";
  }
  function applyTheme() {
    var dark = inTelegram ? tg.colorScheme === "dark"
                          : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark", dark);
    if (inTelegram) {
      var bg = dark ? "#111613" : "#F5F7F4";
      try { tg.setHeaderColor(bg); tg.setBackgroundColor(bg); tg.setBottomBarColor && tg.setBottomBarColor(bg); } catch (e) {}
    }
  }

  // ---------- state and navigation ----------
  var S = {
    role: "client", tab: "book", cat: "All", stack: ["home"],
    service: null, day: null, slot: null, moving: null, ownerDay: today(),
    name: userName(), note: "", lastBooking: null
  };
  function startRole() {
    var want = "";
    try { want = (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || ""; } catch (e) {}
    var q = window.location.search + window.location.hash;
    if (want === "owner" || /(\?|&|#)view=owner\b|#owner\b/.test(q)) return "owner";
    return "client";
  }
  function screen() { return S.stack[S.stack.length - 1]; }
  function go(name) { S.stack.push(name); render(true); }
  function back() {
    if (S.stack.length > 1) { S.stack.pop(); render(true); }
  }
  function home(role) {
    S.role = role; S.stack = [role === "owner" ? "owner" : "home"];
    S.service = null; S.slot = null; S.moving = null;
    render(true);
  }

  // ---------- views ----------
  var CHECK = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="color:var(--on)"><path d="M3.5 8.5l3 3 6-7"/></svg>';
  var BIGCHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" style="color:var(--on)"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';

  function roleSwitch() {
    return '<div class="seg role" role="group" aria-label="Demo view">' +
      '<button data-act="role" data-v="client" aria-pressed="' + (S.role === "client") + '">Client</button>' +
      '<button data-act="role" data-v="owner" aria-pressed="' + (S.role === "owner") + '">Owner</button></div>';
  }
  function topRow() {
    return '<div class="top">' + roleSwitch() + '<span class="demo">Demo · sample data</span></div>';
  }
  function footer() {
    return '<p class="foot">Sample data only. Nothing here reaches a real salon.<br><button data-act="reset">Reset the demo</button></p>';
  }
  function statusChip(st) {
    var map = { confirmed: ["ok", "Confirmed"], waiting: ["warn", "Waiting"], cancelled: ["bad", "Cancelled"] };
    return '<em class="st ' + map[st][0] + '">' + map[st][1] + '</em>';
  }

  function viewHome() {
    var mineCount = upcomingMine().length;
    var h = topRow() +
      '<div class="hero"><h1>' + SALON.name + '</h1><p>' + SALON.city + ' · ' + openLine() + '</p></div>' +
      '<div class="seg tabs" role="tablist">' +
      '<button role="tab" data-act="tab" data-v="book" aria-pressed="' + (S.tab === "book") + '">Book</button>' +
      '<button role="tab" data-act="tab" data-v="mine" aria-pressed="' + (S.tab === "mine") + '">My appointments' + (mineCount ? " · " + mineCount : "") + '</button></div>';
    if (S.tab === "book") {
      h += serviceList();
      return { html: h + footer(), bar: barBtn(S.service ? "Choose a time · " + money(svc(S.service).price) : "Pick a service", "to-time", !S.service) };
    }
    return { html: h + mineList() + footer(), bar: "" };
  }
  function openLine() {
    var t = today();
    if (isClosed(t)) return "closed today, open tomorrow 10:00–20:00";
    return "open today " + hm(SALON.open) + "–" + hm(SALON.close);
  }
  function serviceList() {
    var chips = CATS.map(function (c) {
      return '<button class="chip" data-act="cat" data-v="' + c + '" aria-pressed="' + (S.cat === c) + '">' + c + '</button>';
    }).join("");
    var cards = SERVICES.filter(function (s) { return S.cat === "All" || s.cat === S.cat; }).map(function (s) {
      return '<button class="card svc" data-act="svc" data-v="' + s.id + '" aria-pressed="' + (S.service === s.id) + '">' +
        '<span class="tick">' + CHECK + '</span><span class="m"><b>' + esc(s.name) + '</b><span>' + s.cat + ' · ' + dur(s.dur) + '</span></span>' +
        '<span class="price">' + money(s.price) + '</span></button>';
    }).join("");
    return '<div class="chips" role="group" aria-label="Category">' + chips + '</div><div class="list">' + cards + '</div>';
  }
  function upcomingMine() {
    var t = today(), now = nowMin();
    return store.mine.filter(function (b) {
      return b.status !== "cancelled" && (b.day > t || (b.day === t && b.start + svc(b.svc).dur > now));
    }).sort(function (a, b) { return (a.day + hm(a.start)).localeCompare(b.day + hm(b.start)); });
  }
  function mineList() {
    var list = upcomingMine();
    if (!list.length) {
      return '<div class="card blank"><h2>No appointments yet</h2><p>Book a service and it shows up here, with options to move or cancel it.</p>' +
        '<button class="btn" data-act="tab" data-v="book">Book a service</button></div>';
    }
    return '<div class="list">' + list.map(function (b) {
      var s = svc(b.svc);
      return '<div class="card appt"><div class="h"><div><b>' + esc(s.name) + '</b><div class="when">' + dayWord(b.day) + ', ' +
        hm(b.start) + '–' + hm(b.start + s.dur) + ' · ' + money(s.price) + '</div></div>' + statusChip(b.status) + '</div>' +
        '<div class="acts"><button data-act="move" data-v="' + b.id + '">Move</button>' +
        '<button class="x" data-act="ask-cancel" data-v="' + b.id + '">Cancel</button></div></div>';
    }).join("") + '</div>' +
      '<div class="note"><b>🔔 Reminders</b><span>The bot messages you the day before each appointment, with Confirm and Cancel buttons.</span></div>';
  }

  function viewTime() {
    var s = svc(S.service);
    if (!S.day || isClosed(S.day)) S.day = firstOpenDay(S.moving ? S.day || today() : today());
    var backTo = S.moving ? "My appointments" : S.role === "owner" ? "Services" : "Services";
    var strip = "";
    for (var i = 0; i < DAYS_AHEAD; i++) {
      var d = addDays(today(), i), dd = fromIso(d), closed = isClosed(d);
      strip += '<button class="day" data-act="day" data-v="' + d + '"' + (closed ? " disabled aria-label=\"Closed\"" : "") +
        ' aria-pressed="' + (S.day === d) + '"><small>' + (i === 0 ? "Today" : WD[dd.getDay()]) + '</small><b>' + dd.getDate() + '</b></button>';
    }
    var slots = slotsFor(S.day, s, S.moving), groups = [["Morning", 0, 12 * 60], ["Afternoon", 12 * 60, 17 * 60], ["Evening", 17 * 60, 24 * 60]];
    var body = "";
    groups.forEach(function (g) {
      var part = slots.filter(function (x) { return x.start >= g[1] && x.start < g[2]; });
      if (!part.length) return;
      body += '<div class="label">' + g[0] + '</div><div class="slots">' + part.map(function (x) {
        return '<button class="slot" data-act="slot" data-v="' + x.start + '"' + (x.free ? "" : " disabled aria-label=\"" + hm(x.start) + " taken\"") +
          ' aria-pressed="' + (S.slot === x.start) + '">' + hm(x.start) + '</button>';
      }).join("") + '</div>';
    });
    if (!slots.some(function (x) { return x.free; })) {
      body = '<div class="label">Times</div><div class="empty">' +
        (S.day === today() ? "No free times left today. Pick another day." : "Fully booked. Pick another day.") + '</div>';
    }
    var picked = S.slot != null
      ? '<div class="note"><b>' + fmtDay(S.day) + ', ' + hm(S.slot) + '–' + hm(S.slot + s.dur) + '</b><span>🔔 Reminder in Telegram the day before</span></div>' : "";
    var month = MONTHS[fromIso(S.day).getMonth()];
    var html = '<button class="link" data-act="back">‹ ' + backTo + '</button>' +
      '<div class="card picked"><b>' + esc(s.name) + '</b><span>' + dur(s.dur) + ' · ' + money(s.price) + (S.moving ? " · moving your booking" : "") + '</span></div>' +
      '<div class="label">' + month + '</div><div class="strip" id="strip">' + strip + '</div>' + body + picked;
    var label = S.slot == null ? "Pick a time" : (S.moving ? "Move to " : "Book for ") + hm(S.slot);
    return { html: html, bar: barBtn(label, S.moving ? "do-move" : "to-confirm", S.slot == null) };
  }

  function viewConfirm() {
    var s = svc(S.service), owner = S.role === "owner";
    var html = '<button class="link" data-act="back">‹ Times</button>' +
      '<h1 style="margin-top:10px">' + (owner ? "New booking" : "Check and confirm") + '</h1>' +
      '<div class="card sum">' +
      line("Service", esc(s.name)) + line("When", fmtDay(S.day) + ", " + hm(S.slot) + "–" + hm(S.slot + s.dur)) +
      line("Duration", dur(s.dur)) + line("Price", money(s.price)) + '</div>' +
      '<label class="field"><span>' + (owner ? "Client name" : "Your name") + '</span>' +
      '<input id="f-name" maxlength="40" autocomplete="given-name" placeholder="' + (owner ? "Client name" : "Name") + '" value="' + esc(S.name) + '"></label>' +
      '<label class="field"><span>Note for the salon (optional)</span><textarea id="f-note" rows="2" maxlength="200" placeholder="Anything we should know">' + esc(S.note) + '</textarea></label>' +
      (owner ? "" : '<div class="note"><b>🔔 You\'ll get a reminder</b><span>The bot messages you in Telegram the day before, with Confirm and Cancel buttons.</span></div>');
    return { html: html, bar: barBtn(owner ? "Save booking" : "Confirm booking", "book", !S.name.trim()) };
  }
  function line(k, v) { return '<div class="l"><span>' + k + '</span><b>' + v + '</b></div>'; }

  function viewDone() {
    var b = S.lastBooking, s = svc(b.svc);
    var html = '<div class="done"><div class="big">' + BIGCHECK + '</div><h1>You\'re booked</h1>' +
      '<p>See you on ' + fmtDay(b.day) + ' at ' + hm(b.start) + '.</p>' +
      '<div class="card sum">' + line("Service", esc(s.name)) + line("When", fmtDay(b.day) + ", " + hm(b.start) + "–" + hm(b.start + s.dur)) +
      line("Price", money(s.price)) + '</div>' +
      '<div class="note" style="text-align:left"><b>🔔 Reminder the day before</b><span>In the real bot it arrives in this chat with Confirm and Cancel. This demo sends nothing.</span></div></div>';
    return { html: html, bar: '<div class="bar"><div class="in"><button class="btn ghost" data-act="see-mine">My appointments</button><button class="btn" data-act="finish">Done</button></div></div>' };
  }

  function viewOwner() {
    var d = S.ownerDay, list = bookingsFor(d), t = today();
    var counts = { confirmed: 0, waiting: 0, cancelled: 0 };
    list.forEach(function (b) { counts[b.status]++; });
    var active = list.length - counts.cancelled;
    var html = topRow() +
      '<div class="hero"><h1>' + dayWord(d) + '</h1><p>' + fmtDay(d) + ' · ' +
      (isClosed(d) ? "closed" : active + (active === 1 ? " booking" : " bookings")) + '</p></div>' +
      '<div class="daynav"><button data-act="oday" data-v="-1" aria-label="Previous day"' + (d <= t ? " disabled" : "") + '>‹</button>' +
      '<span class="mute">' + (d === t ? "Now " + hm(nowMin()) : "") + '</span>' +
      '<button data-act="oday" data-v="1" aria-label="Next day"' + (d >= addDays(t, DAYS_AHEAD - 1) ? " disabled" : "") + '>›</button></div>';
    if (isClosed(d)) {
      html += '<div class="closed" style="margin-top:16px">Closed on Sundays.</div>';
      return { html: html + footer(), bar: "" };
    }
    html += '<div class="stats"><div class="ok"><b>' + counts.confirmed + '</b><span>confirmed</span></div>' +
      '<div class="warn"><b>' + counts.waiting + '</b><span>waiting</span></div>' +
      '<div class="bad"><b>' + counts.cancelled + '</b><span>cancelled</span></div></div><div class="timeline">';
    var now = nowMin(), drewNow = d !== t || now < SALON.open || now >= SALON.close;
    if (!list.length) html += '<div class="closed">No bookings yet.</div>';
    list.forEach(function (b) {
      if (!drewNow && b.start > now) { html += nowLine(now); drewNow = true; }
      var s = svc(b.svc), cls = { confirmed: "ok", waiting: "warn", cancelled: "bad" }[b.status];
      html += '<button class="tl ' + cls + '" data-act="obook" data-v="' + b.id + '"><span class="t">' + hm(b.start) + '</span>' +
        '<span class="c"><span class="who"><b>' + esc(b.client) + (b.mine ? '<span class="mine-tag">yours</span>' : "") + '</b><span>' +
        esc(s.name) + ' · ' + dur(s.dur) + '</span></span>' + statusChip(b.status) + '</span></button>';
    });
    if (!drewNow) html += nowLine(now);
    html += '</div>';
    return { html: html + footer(), bar: barBtn("＋ Add booking", "o-add", false) };
  }
  function nowLine(now) { return '<div class="now"><span>' + hm(now) + '</span><i></i></div>'; }

  function viewPick() {
    var html = '<button class="link" data-act="back">‹ Day view</button><h1 style="margin:10px 0 14px">New booking</h1>' + serviceList();
    return { html: html, bar: barBtn(S.service ? "Choose a time" : "Pick a service", "to-time", !S.service) };
  }

  function barBtn(label, act, disabled) {
    return '<div class="bar"><div class="in"><button class="btn" data-act="' + act + '"' + (disabled ? " disabled" : "") + '>' + label + '</button></div></div>';
  }

  var VIEWS = { home: viewHome, time: viewTime, confirm: viewConfirm, done: viewDone, owner: viewOwner, pick: viewPick };

  function render(fresh) {
    var v = VIEWS[screen()]();
    var app = $("#app");
    var keepScroll = !fresh ? window.scrollY : 0;
    var strip = $("#strip"), stripX = strip && !fresh ? strip.scrollLeft : null;
    app.innerHTML = '<main class="page' + (fresh ? "" : " still") + '">' + v.html + '</main>' + v.bar;
    if (!fresh) app.querySelector(".page").style.animation = "none";
    window.scrollTo(0, keepScroll);
    var ns = $("#strip");
    if (ns) {
      if (stripX != null) ns.scrollLeft = stripX;
      else {
        var on = ns.querySelector("[aria-pressed=true]");
        var idx = on ? Array.prototype.indexOf.call(ns.children, on) : 0;
        ns.scrollLeft = idx < 4 ? 0 : on.getBoundingClientRect().left - ns.firstElementChild.getBoundingClientRect().left;
      }
    }
    if (inTelegram && tg.BackButton) {
      try { if (S.stack.length > 1) tg.BackButton.show(); else tg.BackButton.hide(); } catch (e) {}
    }
  }

  // ---------- sheets and toast ----------
  function sheet(html) {
    $("#sheet-root").innerHTML = '<div class="scrim" data-act="close-sheet"></div><div class="sheet" role="dialog" aria-modal="true"><div class="grab"></div>' + html + '</div>';
    var first = $("#sheet-root .sheet button");
    if (first) first.focus({ preventScroll: true });
  }
  function closeSheet() { $("#sheet-root").innerHTML = ""; }
  var toastTimer;
  function toast(text) {
    var t = $("#toast");
    t.textContent = text; t.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.classList.remove("show"); }, 2400);
  }

  // ---------- actions ----------
  var ACTIONS = {
    role: function (v) { if (v !== S.role) { haptic("select"); home(v); } },
    tab: function (v) { S.tab = v; haptic("select"); render(false); window.scrollTo(0, 0); },
    cat: function (v) { S.cat = v; haptic("select"); render(false); },
    svc: function (v) { S.service = v; haptic("select"); render(false); },
    "to-time": function () {
      if (!S.service) return;
      S.day = firstFreeDay(S.role === "owner" ? S.ownerDay : today(), svc(S.service));
      S.slot = null; go("time");
    },
    day: function (v) { S.day = v; S.slot = null; haptic("select"); render(false); },
    slot: function (v) { S.slot = +v; haptic("select"); render(false); },
    "to-confirm": function () { if (S.slot != null) go("confirm"); },
    book: function () {
      if (!S.name.trim()) return;
      if (!isFree(S.day, S.slot, svc(S.service).dur)) { toast("That time was just taken. Pick another."); back(); return; }
      var owner = S.role === "owner";
      var b = { id: newId(owner ? "o" : "m"), day: S.day, start: S.slot, svc: S.service,
                client: S.name.trim(), note: S.note.trim(), status: owner ? "waiting" : "confirmed", mine: !owner };
      (owner ? store.added : store.mine).push(b); save();
      haptic("success");
      S.note = ""; S.slot = null;
      if (owner) {
        S.ownerDay = b.day; S.service = null; S.name = userName();
        S.stack = ["owner"]; render(true); toast("Booking saved for " + b.client);
      } else {
        S.lastBooking = b; S.stack = ["home", "done"]; render(true);
      }
    },
    "see-mine": function () { S.tab = "mine"; S.service = null; S.stack = ["home"]; render(true); },
    finish: function () { S.tab = "book"; S.service = null; S.stack = ["home"]; render(true); },
    move: function (v) {
      var b = findBooking(v); if (!b) return;
      S.moving = v; S.service = b.svc; S.slot = null;
      S.day = firstFreeDay(b.day < today() ? today() : b.day, svc(b.svc), v);
      go("time");
    },
    "do-move": function () {
      var b = findBooking(S.moving); if (!b || S.slot == null) return;
      b.day = S.day; b.start = S.slot; b.status = "confirmed"; save();
      haptic("success");
      var msg = "Moved to " + fmtDay(b.day) + ", " + hm(b.start);
      S.moving = null; S.service = null; S.slot = null; S.tab = "mine"; S.stack = ["home"]; render(true); toast(msg);
    },
    "ask-cancel": function (v) {
      var b = findBooking(v); if (!b) return; var s = svc(b.svc);
      sheet('<h2>Cancel this appointment?</h2><p class="mute">' + esc(s.name) + ', ' + fmtDay(b.day) + ' at ' + hm(b.start) +
        '. The salon is told right away.</p><div class="btns"><button class="btn danger" data-act="do-cancel" data-v="' + b.id + '">Yes, cancel it</button>' +
        '<button class="btn ghost" data-act="close-sheet">Keep it</button></div>');
    },
    "do-cancel": function (v) { setStatus(v, "cancelled"); haptic("warning"); closeSheet(); render(false); toast("Appointment cancelled"); },
    oday: function (v) { S.ownerDay = addDays(S.ownerDay, +v); haptic("select"); render(false); },
    obook: function (v) {
      var b = findBooking(v); if (!b) return; var s = svc(b.svc);
      var btns = "";
      if (b.status === "waiting") btns += '<button class="btn" data-act="o-status" data-v="' + b.id + '|confirmed">Mark as confirmed</button>';
      if (b.status !== "cancelled") btns += '<button class="btn danger" data-act="o-status" data-v="' + b.id + '|cancelled">Cancel booking</button>';
      else btns += '<button class="btn" data-act="o-status" data-v="' + b.id + '|confirmed">Restore booking</button>';
      btns += '<button class="btn ghost" data-act="close-sheet">Close</button>';
      sheet('<div class="row"><h2>' + esc(b.client) + '</h2>' + statusChip(b.status) + '</div>' +
        '<div class="card sum">' + line("Service", esc(s.name)) + line("When", fmtDay(b.day) + ", " + hm(b.start) + "–" + hm(b.start + s.dur)) +
        line("Price", money(s.price)) + (b.note ? line("Note", esc(b.note)) : "") + '</div>' +
        '<p class="mute" style="margin-top:12px;font-size:13px">' +
        (b.status === "waiting" ? "The reminder went out. The client hasn't answered yet." :
         b.status === "confirmed" ? "The client confirmed from the reminder." : "Cancelled. The slot is free again.") +
        '</p><div class="btns">' + btns + '</div>');
    },
    "o-status": function (v) {
      var p = v.split("|"); setStatus(p[0], p[1]); haptic("success"); closeSheet(); render(false);
      toast(p[1] === "cancelled" ? "Booking cancelled" : "Booking confirmed");
    },
    "o-add": function () { S.service = null; S.cat = "All"; S.name = ""; go("pick"); },
    back: function () { back(); },
    "close-sheet": function () { closeSheet(); },
    reset: function () {
      try { window.localStorage.removeItem(STORE_KEY); } catch (e) {}
      store = blankStore(); genCache = {}; S.tab = "book"; S.service = null; S.cat = "All";
      S.ownerDay = today(); S.name = userName(); closeSheet(); home(S.role); toast("Demo reset");
    }
  };

  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-act]");
    if (!el || el.disabled) return;
    var fn = ACTIONS[el.getAttribute("data-act")];
    if (fn) { e.preventDefault(); fn(el.getAttribute("data-v")); }
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "f-name") {
      S.name = e.target.value;
      var btn = document.querySelector(".bar .btn");
      if (btn) btn.disabled = !S.name.trim();
    }
    if (e.target.id === "f-note") S.note = e.target.value;
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && $("#sheet-root").innerHTML) closeSheet();
  });

  // ---------- start ----------
  if (inTelegram) {
    try { tg.ready(); tg.expand(); } catch (e) {}
    try { tg.onEvent("themeChanged", applyTheme); } catch (e) {}
    try { tg.BackButton.onClick(function () { if ($("#sheet-root").innerHTML) closeSheet(); else back(); }); } catch (e) {}
  } else if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", applyTheme);
  }
  applyTheme();
  S.role = startRole();
  S.stack = [S.role === "owner" ? "owner" : "home"];
  render(true);
  // Keep the "now" line and today's free times current while the app stays open.
  setInterval(function () {
    var sc = screen();
    if ((sc === "owner" || sc === "time") && !$("#sheet-root").innerHTML) render(false);
  }, 60000);

  window.__salonDemo = { state: S, store: function () { return store; }, bookingsFor: bookingsFor, slotsFor: slotsFor };
})();
