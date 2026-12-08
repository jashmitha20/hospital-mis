(function () {
"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = v => "\u20b9" + Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const LBL = { reports: "Reports", patients: "Patients", appointments: "Appointments", beds: "Beds", pharmacy: "Pharmacy", billing: "Billing", audit: "Audit log", mypatients: "My patients" };
const PAL = ["#0b7a75", "#e0a030", "#4a6fa5", "#c0392b", "#8e5ea2", "#7f8c8d"];
const PAGE = document.body.dataset.page || "";
let U = null, S = null, R = null, A = null, tab = null, msg = null, cons = null, last = Date.now(), idle = null, fSearch = "";

async function api(method, url, body) {
  const r = await fetch(url, { method, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Requested-With": "HospitalMIS" }, body: body ? JSON.stringify(body) : undefined });
  let d = {}; try { d = await r.json(); } catch (e) {}
  if (r.status === 401 && U && url !== "/api/login") { U = null; toLogin("Your session has expired. Please sign in again."); throw new Error("auth"); }
  if (!r.ok) throw new Error(d.error || "Something went wrong.");
  return d;
}
const v = id => { const e = document.getElementById(id); return e ? e.value : ""; };
const pname = id => { const p = S.patients.find(x => x.id === id); return p ? p.name : "P" + id; };
const today = () => S.today;
function nights(from) { return Math.round((new Date(S.today) - new Date(from)) / 864e5); }

// ------------------------------------------------------------ login / session
function toLogin(m) { try { if (m) sessionStorage.setItem("mis_msg", m); } catch (e) {} location.replace("/"); }
function showLogin(m) {
  if (!m) { try { m = sessionStorage.getItem("mis_msg"); sessionStorage.removeItem("mis_msg"); } catch (e) {} }
  document.body.className = "locked"; $("#auth").className = "";
  $("#lgbox").innerHTML = `<h2>&#127973; Hospital MIS</h2><p class="muted">Secure staff sign-in</p>
  <label for="lu">Username</label><input id="lu" autocomplete="username" autocapitalize="off">
  <label for="lp">Password</label><input id="lp" type="password" autocomplete="current-password">
  <div class="chk"><input type="checkbox" id="ls"><label for="ls">Show password</label></div>
  <div class="err" id="le"></div><button class="btn" id="lb">Sign in</button>
  <div class="sec"><span>Server-side login</span><span>PBKDF2 password hashes</span><span>3-try lockout</span><span>SQLite database</span></div>
  <details><summary>Demo accounts (for evaluation)</summary><table><tr><th>User</th><th>Password</th><th>Role</th></tr>
  ${[["manager", "Manager@123", "Manager"], ["reception", "Reception@123", "Receptionist"], ["nurse", "Nurse@1234", "Nurse"], ["pharmacist", "Pharmacist@123", "Pharmacist"], ["accounts", "Accounts@123", "Accountant"], ["drmehta", "DrMehta@123", "Dr. Mehta"], ["drrao", "DrRao@12345", "Dr. Rao"], ["driyer", "DrIyer@1234", "Dr. Iyer"]].map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td></tr>`).join("")}</table></details>`;
  const err = t => { const e = $("#le"); e.textContent = t; e.style.display = "block"; };
  if (m) err(m);
  $("#ls").onchange = e => { $("#lp").type = e.target.checked ? "text" : "password"; };
  const go = async () => {
    try { const d = await api("POST", "/api/login", { username: v("lu"), password: v("lp") }); await start(d.user); }
    catch (e) { if (e.message !== "auth") err(e.message); }
  };
  $("#lb").onclick = go; $("#lp").onkeydown = e => { if (e.key === "Enter") go(); }; $("#lu").onkeydown = e => { if (e.key === "Enter") $("#lp").focus(); };
  $("#lu").focus();
}
async function start(user) {
  U = user; msg = null; cons = null; last = Date.now();
  if (!PAGE || !U.modules.includes(PAGE)) { location.replace("/" + U.modules[0]); return; }
  tab = PAGE;
  document.body.className = ""; $("#auth").className = "";
  $("#who").innerHTML = `Signed in as <b>${esc(U.name)}</b> (${esc(U.role)})`;
  await load(); render();
  if (idle) clearInterval(idle);
  idle = setInterval(() => { if (U && Date.now() - last > 300000) logout("Session expired after 5 minutes of inactivity."); }, 5000);
}
async function logout(m) { try { await api("POST", "/api/logout"); } catch (e) {} U = null; if (idle) clearInterval(idle); toLogin(m); }
async function load() {
  S = await api("GET", "/api/state");
  if (tab === "reports") R = await api("GET", "/api/reports");
  if (tab === "audit") A = await api("GET", "/api/audit");
}
["click", "keydown", "mousemove", "touchstart"].forEach(e => document.addEventListener(e, () => { last = Date.now(); }, true));

// ------------------------------------------------------------ rendering
function render() {
  if (!U) return;
  $("#nav").innerHTML = U.modules.map(m => `<a href="/${m}" class="${m === tab ? "on" : ""}">${LBL[m]}</a>`).join("");
  const body = { reports, patients, appointments, mypatients, pharmacy, beds, billing, audit }[tab]();
  $("#view").innerHTML = `<div id="msg" class="msg ${msg ? (msg.ok ? "ok" : "bad") : ""}" style="${msg ? "" : "display:none"}">${msg ? esc(msg.t) : ""}</div>` + body;
}
function say(t, ok) { msg = { t, ok }; const m = $("#msg"); if (m) { m.className = "msg " + (ok ? "ok" : "bad"); m.style.display = ""; m.textContent = t; window.scrollTo(0, 0); } }
async function act(fn, keepCons) {
  try { const d = await fn(); msg = { t: d.message, ok: 1 }; if (!keepCons) cons = null; await load(); render(); window.scrollTo(0, 0); }
  catch (e) { if (e.message !== "auth") say(e.message, 0); }
}
const table = (h, rows) => `<div class="tw"><table><tr>${h.map(x => `<th>${x}</th>`).join("")}</tr>${rows || `<tr><td colspan="${h.length}" class="muted">Nothing here yet.</td></tr>`}</table></div>`;
const opts = (arr, f) => arr.map(f).join("");
const card = (t, b) => `<div class="card"><h3>${t}</h3>${b}</div>`;

function patients() {
  const rows = S.patients.filter(p => !fSearch || (p.name + " P" + p.id).toLowerCase().includes(fSearch.toLowerCase())).map(p =>
    `<tr><td>P${p.id}</td><td>${esc(p.name)}</td><td>${p.age} / ${esc(p.gender[0])}</td><td>${esc(p.phone || "-")}</td><td>${esc(p.allergy || "-")}</td><td>${p.bed ? `<span class="tag">Bed ${esc(p.bed)}</span>` : "-"}</td><td>${p.pending ? inr(p.pending) : "-"}</td></tr>`).join("");
  return card("Register patient", `<div class="row"><input id="pn" placeholder="Full name"><input id="pa" type="number" min="0" max="120" placeholder="Age"><select id="pg"><option value="">Gender</option><option>Male</option><option>Female</option><option>Other</option></select><input id="pp" maxlength="10" placeholder="Mobile (10 digits)"><input id="pl" placeholder="Known allergies (comma separated)"><button class="btn" data-a="addPatient">Register</button></div>`)
    + card("Patients", `<input id="ps" placeholder="Search by name or ID" value="${esc(fSearch)}" style="margin-bottom:8px;width:100%">` + table(["ID", "Name", "Age / Sex", "Mobile", "Allergies", "Status", "Pending"], rows));
}
function appointments() {
  const mx = new Date(S.today); mx.setMonth(mx.getMonth() + 2); const mxs = mx.toISOString().slice(0, 10);
  const rows = S.appointments.map(a => `<tr><td>A${a.id}</td><td>${esc(a.patient)}</td><td>${esc(a.doctor)}</td><td>${a.date} ${a.time}</td><td><span class="tag ${a.status === "Cancelled" ? "r" : ""}">${a.status}</span></td><td>${a.status === "Booked" ? `<button class="btn s alt" data-a="cancelAppt" data-id="${a.id}">Cancel</button>` : ""}</td></tr>`).join("");
  return card("Book appointment", `<div class="row"><select id="ap"><option value="">Select patient</option>${opts(S.patients, p => `<option value="${p.id}">${esc(p.name)} (P${p.id})</option>`)}</select>
  <select id="ad">${opts(S.doctors, d => `<option value="${esc(d.name)}">${esc(d.name)} - ${esc(d.speciality)}</option>`)}</select>
  <input id="adt" type="date" value="${S.today}" min="${S.today}" max="${mxs}"><select id="at">${opts(S.slots, t => `<option>${t}</option>`)}</select><button class="btn" data-a="book">Book</button></div>
  <p class="plain">Bookings are open from today up to two months ahead. The server refuses a slot that is already booked.</p>`) + card("Appointments", table(["ID", "Patient", "Doctor", "When", "Status", ""], rows));
}
function mypatients() {
  if (cons) return consult();
  const rows = S.appointments.map(a => `<tr><td>${a.date} ${a.time}</td><td>${esc(a.patient)}</td><td>${a.age} / ${esc(a.gender[0])}</td><td>${esc(a.allergy || "-")}</td><td>${a.date === S.today ? `<button class="btn s" data-a="startConsult" data-id="${a.id}">Consult</button>` : `<span class="muted">Not today</span>`}</td></tr>`).join("");
  const rx = S.my_rx.map(r => `<tr><td>R${r.id}</td><td>${r.date}</td><td>${esc(r.patient)}</td><td>${r.items.map(i => `${esc(i.name)} x ${i.qty}`).join("<br>")}</td><td><span class="tag">${r.status}</span></td></tr>`).join("");
  const d = S.doctors.find(x => x.name === U.role);
  return card(`${esc(U.role)} - ${esc(d ? d.speciality : "")}`, `<p class="muted">Your booked appointments. You can start a consultation only on the day of the appointment.</p>` + table(["When", "Patient", "Age / Sex", "Allergies", ""], rows))
    + card("Prescriptions you wrote", table(["Rx", "Date", "Patient", "Medicines", "Status"], rx));
}
function consult() {
  const a = cons.appt, d = S.doctors.find(x => x.name === U.role), sug = S.medicines.filter(m => d.suggested.includes(m.name)), rest = S.medicines.filter(m => !d.suggested.includes(m.name));
  const mopt = m => `<option value="${m.id}">${esc(m.name)} (stock ${m.stock})</option>`;
  const rows = cons.draft.map((i, k) => `<tr><td>${esc(i.name)}</td><td>${i.qty}</td><td>${esc(i.dosage)}</td><td><button class="btn s alt" data-a="rmDraft" data-id="${k}">Remove</button></td></tr>`).join("");
  return card(`Consultation: ${esc(a.patient)}`, `<p>${a.age} yrs &middot; ${esc(a.gender)}<br>Allergies: <b style="color:var(--warn)">${esc(a.allergy || "none recorded")}</b></p>
  <textarea id="notes" placeholder="Diagnosis and consultation notes">${esc(cons.notes || "")}</textarea><h3 style="margin-top:12px">Prescription</h3>
  <div class="row"><select id="dm"><optgroup label="Suggested for ${esc(d.speciality)}">${sug.map(mopt).join("")}</optgroup><optgroup label="Other medicines">${rest.map(mopt).join("")}</optgroup></select><input id="dq" type="number" min="1" placeholder="Qty"><input id="dd" placeholder="Dosage, e.g. 1 tablet twice daily"><button class="btn alt" data-a="addDraft">Add</button></div>
  ${table(["Medicine", "Qty", "Dosage", ""], rows)}<div class="row" style="margin-top:10px"><button class="btn" data-a="finish">Finish consultation</button><button class="btn alt" data-a="back">Back</button></div>`);
}
function pharmacy() {
  const rx = S.rx.filter(r => r.status === "Pending").map(r => `<tr><td>R${r.id}</td><td>${esc(r.patient)}</td><td>${esc(r.doctor)}<br>${r.date}</td><td>${r.items.map(i => `${esc(i.name)} x ${i.qty} - ${esc(i.dosage)}`).join("<br>")}</td><td><button class="btn s" data-a="dispense" data-id="${r.id}">Dispense</button></td></tr>`).join("");
  const st = S.medicines.map(m => `<tr><td>${esc(m.name)}</td><td>${m.stock}</td><td>${inr(m.price)}</td><td>${m.reorder}</td><td><span class="tag ${m.stock <= m.reorder ? "r" : ""}">${m.stock <= 0 ? "Out of stock" : m.stock <= m.reorder ? "Low stock" : "In stock"}</span></td><td><button class="btn s alt" data-a="rmMed" data-id="${m.id}">Remove</button></td></tr>`).join("");
  return card("Prescriptions waiting to be dispensed", `<p class="muted">Medicines are issued only against a doctor's prescription.</p>` + table(["Rx", "Patient", "Doctor", "Medicines", ""], rx))
    + card("Stock", table(["Medicine", "In stock", "Price", "Reorder level", "Status", ""], st) + `<p class="plain">When stock falls to the reorder level the medicine shows as Low stock and appears in the manager's alerts.</p>`)
    + `<div class="two">` + card("Restock", `<div class="row"><select id="rm">${opts(S.medicines, m => `<option value="${m.id}">${esc(m.name)} (${m.stock} left)</option>`)}</select><input id="rq" type="number" min="1" placeholder="Qty to add"><button class="btn alt" data-a="restock">Add</button></div>`)
    + card("Add new medicine", `<div class="row"><input id="nn" placeholder="Name"><input id="ns" type="number" min="0" placeholder="Stock"><input id="np" type="number" min="0" step="0.5" placeholder="Price \u20b9"><input id="nm" type="number" min="0" placeholder="Reorder level"><button class="btn alt" data-a="addMed">Add</button></div>`) + `</div>`;
}
function beds() {
  const cards = S.beds.map(b => {
    if (b.patient_id) { const n = nights(b.admitted) + 1, over = n > b.expected_days;
      return `<div class="bed occ"><b>${b.id}</b><small>${b.ward} &middot; ${inr(S.rates[b.ward])}/night</small><span>${esc(b.patient)}</span><small>Since ${b.admitted}<br>Day ${n} of ${b.expected_days} ${over ? '<b style="color:var(--warn)">(over expected stay)</b>' : ""}</small><button class="btn s alt" data-a="discharge" data-id="${b.id}">Discharge</button></div>`; }
    return `<div class="bed"><b>${b.id}</b><small>${b.ward} &middot; ${inr(S.rates[b.ward])}/night</small><span>Vacant</span><button class="btn s" data-a="admit" data-id="${b.id}">Admit here</button></div>`; }).join("");
  const mn = new Date(S.today); mn.setDate(mn.getDate() - 30);
  return card("Admit a patient", `<div class="row"><select id="bp"><option value="">Select patient</option>${opts(S.patients.filter(p => !p.bed), p => `<option value="${p.id}">${esc(p.name)} (P${p.id})</option>`)}</select><input id="bd" type="date" value="${S.today}" min="${mn.toISOString().slice(0, 10)}" max="${S.today}"><input id="be" type="number" min="1" max="60" value="3"></div><p class="plain">Fields: patient, admission date, expected stay (days). Then press "Admit here" on a vacant bed. At discharge the server counts the nights from the admission date to today (minimum 1) and adds the bed charge.</p>`) + `<div class="beds">${cards}</div>`;
}
function billing() {
  const sel = window.__bp || "";
  const ch = S.charges.filter(c => String(c.patient_id) === String(sel));
  const total = ch.reduce((s, c) => s + c.amount, 0);
  const bills = S.bills.map(b => `<tr><td>B${b.id}</td><td>${esc(b.patient)}</td><td>${b.date}</td><td>${b.items.map(i => esc(i.description)).join("<br>")}</td><td>${inr(b.total)}</td><td>${b.status === "Paid" ? `<span class="tag">Paid &middot; ${esc(b.mode)}<br>${b.paid_date}</span>` : `<span class="tag r">Unpaid</span><div class="row" style="margin-top:4px"><select id="pm${b.id}" style="flex:1 1 80px">${opts(S.modes, m => `<option>${m}</option>`)}</select><button class="btn s" data-a="pay" data-id="${b.id}">Record payment</button></div>`}</td></tr>`).join("");
  return card("Generate bill", `<select id="bl"><option value="">Select patient</option>${opts(S.patients, p => `<option value="${p.id}" ${String(p.id) === String(sel) ? "selected" : ""}>${esc(p.name)} (P${p.id})</option>`)}</select>
  <p><b>Pending charges (not yet billed)</b></p>${sel ? (ch.length ? table(["Type", "Description", "Amount"], ch.map(c => `<tr><td>${c.category}</td><td>${esc(c.description)}</td><td>${inr(c.amount)}</td></tr>`).join("")) + `<p><b>Total ${inr(total)}</b></p><button class="btn" data-a="genBill">Generate bill</button>` : `<p class="muted">No pending charges for this patient.</p>`) : `<p class="muted">Select a patient.</p>`}`)
    + card("Bills and payments", table(["Bill", "Patient", "Date", "Items", "Total", "Status"], bills));
}
function donut(t, parts, fmt) {
  const tot = parts.reduce((s, p) => s + p.value, 0); fmt = fmt || (x => x);
  if (!tot) return card(t, `<p class="muted">No data yet. Use Load sample data to see this chart.</p>`);
  let off = 25, c = "", lg = "";
  parts.forEach((p, i) => { const pc = p.value / tot * 100; c += `<circle cx="21" cy="21" r="15.9155" fill="none" stroke="${PAL[i % 6]}" stroke-width="7" stroke-dasharray="${pc} ${100 - pc}" stroke-dashoffset="${off}"></circle>`; off -= pc;
    lg += `<div style="display:flex;gap:6px;align-items:center;font-size:.85rem;margin:2px 0"><i style="width:10px;height:10px;border-radius:3px;background:${PAL[i % 6]}"></i><span style="flex:1">${esc(p.label)}</span><b>${fmt(p.value)} (${Math.round(pc)}%)</b></div>`; });
  return card(t, `<div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap"><svg viewBox="0 0 42 42" width="130" height="130"><circle cx="21" cy="21" r="15.9155" fill="none" stroke="var(--line)" stroke-width="7"></circle>${c}<text x="21" y="22.5" text-anchor="middle" font-size="6" font-weight="700" fill="currentColor">${fmt(tot)}</text></svg><div style="flex:1;min-width:150px">${lg}</div></div>`);
}
function cols(t, items, fmt) {
  if (!items.some(i => i.value > 0)) return card(t, `<p class="muted">No data yet. Use Load sample data to see this chart.</p>`);
  const mx = Math.max(...items.map(i => i.value), 1), n = items.length, w = 300, hh = 130, bw = w / n; let s = "";
  items.forEach((i, k) => { const bh = Math.round(i.value / mx * (hh - 34)), x = k * bw + bw * .2;
    s += `<rect x="${x}" y="${hh - 18 - bh}" width="${bw * .6}" height="${bh}" rx="3" fill="${PAL[k % 6]}"></rect><text x="${x + bw * .3}" y="${hh - 21 - bh}" text-anchor="middle" font-size="9" font-weight="700" fill="currentColor">${fmt ? fmt(i.value) : i.value}</text><text x="${x + bw * .3}" y="${hh - 5}" text-anchor="middle" font-size="8.5" fill="currentColor" opacity=".75">${esc(i.label)}</text>`; });
  return card(t, `<svg viewBox="0 0 ${w} ${hh}" width="100%" style="max-height:190px">${s}</svg>`);
}
function reports() {
  const k = R.kpi, rev = R.revenue_by_type.reduce((s, x) => s + x.value, 0);
  const bar = (l, val, tot, right) => `<div class="s2"><span>${esc(l)}</span><span>${right}</span></div><div class="bar"><i style="width:${tot ? Math.round(val / tot * 100) : 0}%"></i></div>`;
  const mx = Math.max(...R.stock.map(m => m.stock), 1);
  return `<div class="kpis"><div class="muted">Patients<b>${k.patients}</b></div><div class="muted">Appointments today<b>${k.appointments_today}</b></div><div class="muted">Bed occupancy<b>${k.occupancy}%</b></div><div class="muted">Revenue collected<b>${inr(k.revenue)}</b></div><div class="muted">Outstanding<b>${inr(k.outstanding)}</b></div><div class="muted">Low or out of stock<b>${k.low_stock}</b></div></div>
  <div class="two">${card("Revenue collected by type", R.revenue_by_type.map(x => bar(x.label, x.value, rev, inr(x.value))).join(""))}${card("Ward occupancy", R.wards.map(w => bar(w.ward, w.occupied, w.total, w.occupied + "/" + w.total)).join(""))}</div>
  <div class="two">${card("Alerts and suggested actions", R.alerts.length ? R.alerts.map(a => `<div class="al">${esc(a)}</div>`).join("") : `<p class="muted">No alerts. Everything is on track.</p>`)}${card("Most prescribed medicines", R.top_medicines.length ? `<ul>${R.top_medicines.map(m => `<li>${esc(m.name)}: ${m.q} prescribed</li>`).join("")}</ul>` : `<p class="muted">No prescriptions yet.</p>`)}</div>
  <h3 style="margin:18px 0 10px">Visual summary</h3><div class="two">${donut("Revenue by type", R.revenue_by_type, inr)}${donut("Bills: paid vs unpaid", R.bills, inr)}${cols("Revenue collected, last 7 days", R.revenue_7d, x => x >= 1000 ? Math.round(x / 1000) + "k" : x)}${cols("Appointments by doctor", R.appts_by_doctor.map(d => ({ label: d.label.replace("Dr. ", ""), value: d.value })))}${donut("Appointment status", R.appt_status)}${cols("Patients by age group", R.age_groups)}</div>
  ${card("Medicine stock vs reorder level", R.stock.map(m => { const lo = m.stock <= m.reorder; return `<div style="font-size:.82rem;display:flex;justify-content:space-between"><span>${esc(m.name)}</span><span>${m.stock}${lo ? ' <b style="color:var(--warn)">low</b>' : ""}</span></div><div class="bar" style="position:relative"><i style="width:${Math.round(m.stock / mx * 100)}%;background:${lo ? "var(--warn)" : "var(--accent)"}"></i><u style="position:absolute;top:-2px;bottom:-2px;left:${Math.round(m.reorder / mx * 100)}%;border-left:2px solid var(--fg)"></u></div>`; }).join("") + `<p class="plain">Black line = reorder level.</p>`)}
  ${U.role === "Manager" ? card("Data tools (Manager)", `<button class="btn s" data-a="sample">Load sample data</button> <button class="btn s alt" data-a="resetAll">Reset all data</button> <span class="plain">Sample data fills the database with hospital activity so every chart can be seen.</span>`) : ""}`;
}
function audit() {
  return card("Audit log", `<p class="${A.intact ? "muted" : ""}">${A.intact ? "\u2705 Integrity check passed: every entry is chained to the previous one with SHA-256." : "\u26a0\ufe0f Integrity check FAILED: the log has been altered."}</p>` + table(["Time", "User", "Role", "Action", "Hash"], A.entries.map(e => `<tr><td>${esc(e.ts)}</td><td>${esc(e.username)}</td><td>${esc(e.role)}</td><td>${esc(e.action)}</td><td><small>${esc(e.hash.slice(0, 10))}\u2026</small></td></tr>`).join("")) + `<p class="plain">Latest 100 of ${A.total} entries, stored in the database.</p>`);
}

// ------------------------------------------------------------ events
document.addEventListener("input", e => { if (e.target.id === "ps") { fSearch = e.target.value; const pos = e.target.selectionStart; render(); const el = $("#ps"); if (el) { el.focus(); el.setSelectionRange(pos, pos); } } });
document.addEventListener("change", e => { if (e.target.id === "bl") { window.__bp = e.target.value; render(); } });
document.addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.id === "out") return logout();
  if (b.id === "chg") return pwOpen();
  const a = b.dataset.a, id = b.dataset.id; if (!a) return;
  const A_ = {
    addPatient: () => act(() => api("POST", "/api/patients", { name: v("pn"), age: v("pa"), gender: v("pg"), phone: v("pp"), allergy: v("pl") })),
    book: () => act(() => api("POST", "/api/appointments", { patient_id: v("ap"), doctor: v("ad"), date: v("adt"), time: v("at") })),
    cancelAppt: () => act(() => api("POST", `/api/appointments/${id}/cancel`)),
    startConsult: () => { cons = { appt: S.appointments.find(x => String(x.id) === id), draft: [], notes: "" }; msg = null; render(); },
    back: () => { cons = null; render(); },
    rmDraft: () => { cons.notes = v("notes"); cons.draft.splice(+id, 1); render(); },
    addDraft: async () => { cons.notes = v("notes"); const mid = v("dm"), q = parseInt(v("dq"), 10), d = v("dd").trim();
      if (!q || q < 1) return say("Enter a valid quantity.", 0); if (!d) return say("Enter dosage instructions.", 0);
      const m = S.medicines.find(x => String(x.id) === mid); if (cons.draft.some(x => String(x.medicine_id) === mid)) return say(`${m.name} is already in this prescription.`, 0);
      try { await api("POST", "/api/check-medicine", { patient_id: cons.appt.patient_id, medicine_id: +mid }); cons.draft.push({ medicine_id: +mid, name: m.name, qty: q, dosage: d }); msg = null; render(); }
      catch (er) { say(er.message, 0); } },
    finish: () => { cons.notes = v("notes"); return act(() => api("POST", `/api/appointments/${cons.appt.id}/consult`, { notes: cons.notes, items: cons.draft.map(i => ({ medicine_id: i.medicine_id, qty: i.qty, dosage: i.dosage })) })); },
    dispense: () => act(() => api("POST", `/api/prescriptions/${id}/dispense`)),
    restock: () => act(() => api("POST", `/api/medicines/${v("rm")}/restock`, { qty: v("rq") })),
    addMed: () => act(() => api("POST", "/api/medicines", { name: v("nn"), stock: v("ns"), price: v("np"), reorder: v("nm") })),
    rmMed: () => { if (confirm("Remove this medicine from stock?")) act(() => api("DELETE", `/api/medicines/${id}`)); },
    admit: () => act(() => api("POST", `/api/beds/${id}/admit`, { patient_id: v("bp"), admitted: v("bd"), expected_days: v("be") })),
    discharge: () => act(() => api("POST", `/api/beds/${id}/discharge`)),
    genBill: () => act(() => api("POST", "/api/bills", { patient_id: window.__bp })),
    pay: () => act(() => api("POST", `/api/bills/${id}/pay`, { mode: v("pm" + id) })),
    sample: () => act(() => api("POST", "/api/admin/sample")),
    resetAll: () => { if (confirm("Delete all hospital data and restore the starting sample data?")) act(() => api("POST", "/api/admin/reset")); }
  }[a];
  if (A_) A_();
});
function pwOpen() {
  $("#auth").className = "modal";
  $("#lgbox").innerHTML = `<h2>Change password</h2><p class="muted">Min 8 characters with upper-case, lower-case and a digit.</p><label>Current password</label><input id="p0" type="password"><label>New password</label><input id="p1" type="password"><label>Confirm new password</label><input id="p2" type="password"><div class="err" id="le"></div><button class="btn" id="pb">Update password</button><button class="btn alt" id="pc">Cancel</button>`;
  $("#pc").onclick = () => { $("#auth").className = ""; };
  $("#pb").onclick = async () => { try { const d = await api("POST", "/api/password", { current: v("p0"), new: v("p1"), confirm: v("p2") }); $("#auth").className = ""; say(d.message, 1); }
    catch (e) { const el = $("#le"); el.textContent = e.message; el.style.display = "block"; } };
}
(async function init() { try { const d = await api("GET", "/api/me"); await start(d.user); } catch (e) { if (PAGE) toLogin(); else showLogin(); } })();
})();
