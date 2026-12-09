"use strict";
const $ = id => document.getElementById(id);
let token = location.hash ? decodeURIComponent(location.hash.slice(1)) : sessionStorage.getItem("kenari-token");
if (location.hash) history.replaceState(null, "", location.pathname);
if (token) sessionStorage.setItem("kenari-token", token);
let view, proof, busy = false;
const num = value => value === null || value === undefined ? "—" : value.toLocaleString("en-MY");
const cash = value => "RM " + value.toLocaleString("en-MY", {minimumFractionDigits:2,maximumFractionDigits:2});
const dayText = value => value == null ? "—" : "Day " + value;
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function badge(text, kind) { return node("span", text, "badge" + (kind ? " " + kind : "")); }
function table(headers, rows) {
  if (!rows.length) return node("p", "No entries for this plan.");
  const el = node("table"), head = node("thead"), header = node("tr"), body = node("tbody");
  headers.forEach(h => { const th = node("th",h); th.scope = "col"; header.append(th); });
  head.append(header);
  for (const row of rows) {
    const tr = node("tr");
    for (const value of row) {
      const cell = node("td");
      cell.append(value instanceof Node ? value : document.createTextNode(String(value ?? "—")));
      tr.append(cell);
    }
    body.append(tr);
  }
  el.append(head,body);
  const wrapper = node("div",undefined,"table-scroll");
  wrapper.append(el);
  return wrapper;
}
async function api(path, data) {
  const response = await fetch("/api/" + path, {
    method: data ? "POST" : "GET",
    headers: {Authorization:"Bearer " + token, ...(data ? {"Content-Type":"application/json"} : {})},
    body:data ? JSON.stringify(data) : undefined,
    signal:AbortSignal.timeout(10000),
  });
  if (response.status === 401) {
    sessionStorage.removeItem("kenari-token");
    token = null;
    $("login").hidden = false;
    $("desk").hidden = true;
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Planner connection failed.");
  return body;
}
function reportError(error) {
  $("error").hidden = !error;
  $("error").textContent = error ? error.message : "";
  if (error) $("connection").textContent = "Check connection or current draft";
}
function runsTable(runs) {
  return table(["Station","Order","Units requested"], runs.map(r => [r.station,r.order,num(r.qty)]));
}
function showView(data) {
  const changed = !view || view.revision !== data.revision;
  view = data;
  $("login").hidden = true;
  $("desk").hidden = false;
  $("practice").hidden = !(view.practice && view.role === "planner");
  $("connection").textContent = view.role === "viewer" ? "Read-only" : "Connected";
  $("preview").disabled = view.finished || view.role !== "planner" || !!view.clock.plan_submitted_today;
  if (!changed) return;
  if (proof && proof.revision !== view.revision) closePreview();
  $("scenario").textContent = view.report.scenario;
  $("day").textContent = view.finished ? "Scenario complete" : "Day " + view.day + " of " + view.last_day;
  $("summary").textContent = view.finished ? "Final simulator results" :
    "Replanned in " + view.replan_ms + " ms · " + view.policy + " sequencing · " + view.clock.mode + " clock";
  const metrics = [["Cost to date",cash(view.report.total_cost)],["On time",view.report.kpi.on_time_pct + "%"],
    ["Orders completed",num(view.report.kpi.orders_done)],["Open orders",num(view.report.kpi.open_orders)],
    ["Today’s runs",num(view.plan.runs.length)],["Materials with gaps",num(view.materials.filter(m => m.short_day !== null).length)]];
  $("metrics").replaceChildren(...metrics.map(([label,value]) => {
    const card = node("div",undefined,"metric"); card.append(node("span",label),node("strong",value)); return card;
  }));
  $("flags").replaceChildren(...(view.flags.length ? view.flags : ["No approval exceptions flagged."]).map(item => node("li",item)));
  $("runs").replaceChildren(runsTable(view.plan.runs));
  $("tomorrow").replaceChildren(runsTable(view.tomorrow));
  $("purchases").replaceChildren(table(["Material","Supplier","Qty","Estimated arrival","Premium","Reason"],
    view.materials.filter(m => m.buy).map(({buy:b}) => [b.material,b.supplier,num(b.qty),dayText(b.eta),cash(b.premium),b.reason])));
  renderMaterials();
  $("order-table").replaceChildren(table(["Order","Product","Due","Priority","Stage WIP","ETA","Risk","Explanation"],
    view.orders.map(o => [o.id,o.product,dayText(o.due),o.rush ? badge("Rush","danger") : cash(o.penalty_per_day)+"/day",
      Object.entries(o.wip).map(([station,qty]) => station+" "+qty+"/"+o.qty).join(" · "),
      dayText(o.projected_day),badge(o.risk,o.risk==="At risk" ? "warning" : ""),o.reason])));
  $("station-table").replaceChildren(table(["Station","Status","Capacity left today","Overtime","Return estimate",...Array.from({length:5},(_,i)=>"Day "+(view.day+i+1))],
    view.stations.map(s => [s.station+" "+s.name,badge(s.status,s.status==="DOWN"?"danger":s.status==="DEGRADED"?"warning":""),
      num(Math.max(0,Math.round((s.capacity[0]+s.overtime-s.used)*10)/10))+" min",s.overtime+" min",dayText(s.return_day),...s.capacity.slice(1)])));
  renderChanges();
}
function renderMaterials() {
  if (!view) return;
  const query = $("material-search").value.trim().toUpperCase();
  const rows = view.materials.filter(m => m.material.includes(query)).map(m => {
    const el = node("details");
    const summary = node("summary",m.material+" · "+num(m.stock)+" in stock · "+m.pos.length+" open PO(s) ");
    if (m.short_day !== null) summary.append(badge("Gap from day "+m.short_day,"warning"));
    if (m.buy) summary.append(document.createTextNode(" "),badge("Buy "+num(m.buy.qty)));
    el.append(summary,node("p","Historical daily demand estimate "+num(m.forecast_daily)+" units"));
    el.append(table(m.positions.map(p=>dayText(p.day)),m.positions.length ? [m.positions.map(p=>num(p.balance))] : []));
    el.append(node("h3","Open purchase orders"),table(["PO","Supplier","Qty","Promised","Adjusted estimate"],
      m.pos.map(p=>[p.id,p.supplier,num(p.qty),dayText(p.promised_arrival),dayText(p.eta)])));
    el.append(node("h3","Requirements by day"),table(["Day","Qty","Products","Job orders"],
      m.needs.map(n=>[dayText(n.day),num(n.qty),n.products.join(", "),n.orders.join(", ")])));
    if (m.buy) el.append(node("p",m.buy.reason+" Estimated arrival "+dayText(m.buy.eta)+"."));
    return el;
  });
  $("material-table").replaceChildren(...(rows.length ? rows : [node("p","No matching materials.")]));
}
function explain(f) {
  switch (f.type) {
    case "breakdown": return f.station+" loses "+Math.round(f.fraction*100)+"% capacity, days "+f.first+"–"+f.end+". "+(f.reason||"");
    case "bom_change": return f.product+" uses "+f.qty+" × "+f.new+" at "+f.station+" from day "+f.effective_day+"; affected old line "+f.old+".";
    case "supplier_delay": return f.supplier+" deliveries for days "+f.first+"–"+f.end+" move by "+f.delay+" days.";
    case "quality_hold": return f.qty+" "+f.material+" reserved from stock on "+dayText(f.effective_day).toLowerCase()+".";
    case "yield_drop": return f.station+" plans for "+Math.round(f.scrap*100)+"% scrap on days "+f.first+"–"+f.end+".";
    default: return f.reason || "See the current plan.";
  }
}
function renderChanges() {
  $("inbox").replaceChildren(...(view.events.length ? view.events.map(f => {
    const el = node("article",undefined,"event");
    el.append(node("h3",f.id+" · "+f.type.replaceAll("_"," ")),badge(f.confidence,f.confidence==="stated"?"":"warning"),
      node("blockquote",f.text),node("p",explain(f)));
    if (f.confidence !== "stated" && view.role === "planner") {
      const button=node("button","Request advisory review","secondary");
      button.addEventListener("click",async () => {
        button.disabled=true;
        try { const hint=await api("ai",{message:f.id});
          el.append(node("p",hint.evidence ? hint.category+": “"+hint.evidence+"” · "+hint.status : hint.status));
        } catch(error) { reportError(error); button.disabled=false; }
      });
      el.append(button);
    }
    return el;
  }) : [node("p","No messages in this briefing.")]));
  const change = view.changes;
  $("compare-label").textContent = change.previous_day
    ? "Previous draft on day "+change.previous_day+" compared with the current draft."
    : "This session has one planning snapshot.";
  const format = {
    orders:o => o ? o.qty+" units · due "+o.due+" · "+(o.rush?"rush · ":"")+o.risk : "—",
    stations:s => s ? s.status+" · "+s.used+" min planned · "+s.overtime+" OT" : "—",
    runs:r => r ? num(r.qty)+" units" : "—",
    purchases:p => p ? num(p.qty)+" via "+p.supplier+(p.expedite?" (expedite)":"") : "—",
  };
  $("diff").replaceChildren(...Object.keys(format).map(key => {
    const el=node("details"); el.append(node("summary",key[0].toUpperCase()+key.slice(1)+" · "+change[key].length+" changes"));
    el.append(table(["Item","Before","After"],change[key].map(d=>[d.key,format[key](d.before),format[key](d.after)]))); return el;
  }));
}
async function refresh() {
  if (!token || busy) return;
  busy = true;
  try { showView(await api("view")); reportError(null); } catch (error) { reportError(error); }
  finally { busy = false; }
}
function closePreview() { proof = null; $("review").hidden = true; }
async function act(callback) {
  if (busy) return;
  busy = true;
  try { reportError(null); await callback(); } catch (error) { reportError(error); }
  finally { busy = false; }
}
$("preview").addEventListener("click",() => act(async () => {
  const result = await api("preview",{revision:view.revision});
  proof = {...result,revision:view.revision};
  $("review").hidden = false;
  $("cut-label").hidden = !result.cuts.length;
  $("cut-confirm").checked = false;
  $("preflight").replaceChildren(node("p",result.cuts.length ?
    "The simulator expects these runs to be curtailed." : "The simulator accepted all requested runs in the dry run."),
    node("p",(view.flags||[]).join(" ")));
  if (result.cuts.length)
    $("preflight").append(table(["Order","Station","Requested","Feasible input","Constraint"],
      result.cuts.map(c => [c.order,c.station,c.requested,c.done+(c.scrapped||0),c.limited_by])));
  $("approve").focus();
}));
$("approve").addEventListener("click",() => act(async () => {
  if (!proof) return;
  await api("approve",{revision:proof.revision,ticket:proof.ticket,accept_cuts:$("cut-confirm").checked});
  closePreview();
  showView(await api("view"));
}));
$("cancel").addEventListener("click",closePreview);
$("refresh").addEventListener("click",refresh);
$("login").addEventListener("submit",event => {
  event.preventDefault();
  token = $("token").value;
  sessionStorage.setItem("kenari-token",token);
  refresh();
});
$("material-search").addEventListener("input",renderMaterials);
$("tabs").addEventListener("click",event => {
  const id = event.target.dataset.panel;
  if (!id) return;
  document.querySelectorAll(".view").forEach(panel => { panel.hidden = panel.id !== id; });
  document.querySelectorAll("#tabs button").forEach(button => {
    if (button.dataset.panel === id) button.setAttribute("aria-current","page");
    else button.removeAttribute("aria-current");
  });
});
$("practice").addEventListener("click",event => {
  const {demo,scenario} = event.target.dataset;
  if (scenario && !confirm("Reset the current practice run?")) return;
  if (demo || scenario) act(async () => { closePreview(); showView(await api("demo",{event:demo,scenario})); });
});
$("login").hidden = Boolean(token);
refresh();
setInterval(refresh,2000);
