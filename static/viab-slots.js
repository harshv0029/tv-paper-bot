/* B-2347 (user 2027-01-01 "Make view 7 viability rule same as view 6", "Do the same for view 8 and 9 too"): the slot editor of Views 7, 8, 9.
   Same three numbers as View 6: min PFnet, min trades, max hold hours (blank = any). viabSlots(view, redraw) -> {get, cell}. */
function viabSlots(view, redraw) {
  const VF = ["pf_min", "min_trades", "max_hold_hrs"], box = document.getElementById("viabbox");
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  let live = null, draft = [], dirty = false;
  box.innerHTML = `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:6px 10px">
      <button id="vs-add">Add slot</button><button id="vs-save">Save slots for View ${view}</button><button id="vs-reset">Discard edits</button>
      <span id="vs-msg" class="dim muted"></span><span id="vs-live" class="dim muted mono" style="margin-left:auto"></span></div>
    <div style="overflow-x:auto"><table><thead><tr><th>On</th><th>Slot name</th>
      <th title="Profit factor after costs over ALL closed paper trades of the rule must be at least this">Min PFnet &ge;</th>
      <th title="The rule's own closed trades, all-time, must be at least this">Min trades &ge;</th>
      <th title="Average hold in session hours (6.25 a trading day) must be at most this; blank = any">Max hold (hrs) &le;</th>
      <th>Pass (saved)</th><th>Admitted first</th><th></th></tr></thead><tbody id="vs-rows"></tbody></table></div>`;
  const $ = id => document.getElementById(id), msg = t => { $("vs-msg").textContent = t; };
  function rows() {
    $("vs-rows").innerHTML = draft.map((x, i) => `<tr><td><input type="checkbox" data-i="${i}" data-k="enabled"${x.enabled ? " checked" : ""}></td>
      <td><input data-i="${i}" data-k="name" value="${esc(x.name)}" style="width:110px"></td>` +
      VF.map(k => `<td><input type="number" data-i="${i}" data-k="${k}" value="${x[k] ?? ""}" step="any" style="width:80px"></td>`).join("") +
      `<td class="mono">${x.count ?? "–"}</td><td class="mono">${x.admits_first ?? "–"}</td><td><button data-i="${i}" data-a="up">↑</button> <button data-i="${i}" data-a="del">Delete</button></td></tr>`).join("")
      || '<tr><td colspan="8">No slots: no rule is viable. Add one.</td></tr>';
  }
  function load() {
    return fetch("/fno-ml-viability?view=" + view, {cache: "no-store"}).then(r => r.json()).then(d => {
      live = d;
      $("vs-live").textContent = (d.restore_pending && d.slots_from_view !== view ? "restoring the saved slots after a restart, do not enter them again · " : "") +
        `${d.slots.filter(x => x.enabled).length} of ${d.slots.length} slots on · ${d.viable_n} rules viable · ` +
        (d.slots_from_view === view ? `saved ${d.saved_ist}` : "View 6's slots, until you save slots here");
      if (!dirty) { draft = (d.slots || []).map(x => ({...x})); rows(); }
      redraw();
    }).catch(() => msg("could not load the viability rule"));
  }
  const edit = t => { dirty = true; msg(t || "unsaved edits"); };
  $("vs-rows").addEventListener("input", e => {
    const {i, k} = e.target.dataset; if (i == null || !k) return;
    const x = draft[+i]; x[k] = k === "enabled" ? e.target.checked : k === "name" ? e.target.value : e.target.value === "" ? null : Number(e.target.value);
    x.count = x.admits_first = null; edit();
  });
  $("vs-rows").addEventListener("click", e => {
    const a = e.target.dataset.a, i = +e.target.dataset.i; if (!a) return;
    if (a === "del") draft.splice(i, 1); else if (i > 0) [draft[i - 1], draft[i]] = [draft[i], draft[i - 1]];
    edit(); rows();
  });
  $("vs-add").onclick = () => {
    if (draft.length >= 8) return msg("At most 8 slots.");
    let k = draft.length + 1; while (draft.some(x => String(x.name).toLowerCase() === "slot " + k)) k++;
    draft.push({name: "Slot " + k, enabled: true, pf_min: null, min_trades: null, max_hold_hrs: null}); edit(); rows();
  };
  $("vs-reset").onclick = () => { dirty = false; msg(""); load(); };
  $("vs-save").onclick = () => {
    if (!draft.some(x => x.enabled)) return msg("Keep at least one slot enabled.");
    fetch("/fno-ml-viability?view=" + view, {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({slots: draft.map(x => Object.fromEntries(["name", "enabled", ...VF].map(f => [f, x[f] ?? null])))})})
      .then(async r => { const d = await r.json(); if (!r.ok) throw new Error(d.detail || r.status); dirty = false; msg("saved"); return load(); })
      .catch(err => msg("not saved: " + err.message));
  };
  load(); setInterval(load, 60000);
  const get = tag => ((live || {}).variants || {})[tag] || {};
  const cell = tag => {
    const e = get(tag), why = Object.entries(e.fails || {}).map(([n, f]) => n + ": " + (f.length ? "fails " + f.join(", ") : "pass")).join(" | ");
    return `<td title="${esc(why || "no enabled slot")}">${e.admitted_by ? `<span class="up">✔ ${esc(e.admitted_by)}</span>` : '<span class="dim muted">no</span>'}${e.on_backtest ? '<br><small class="dim muted">on its backtest</small>' : ""}</td>`;
  };
  return {get, cell};
}
