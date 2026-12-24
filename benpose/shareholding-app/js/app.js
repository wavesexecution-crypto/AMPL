/* AMPL Capital — Shareholding Intelligence (module of the AMPL Operating System shell).
   Presentation only: all figures come live from Neon via /api/db/* endpoints. */
(function () {
  "use strict";
  var D = window.AMPL_DATA;
  var view = document.getElementById("view");
  var searchEl = document.getElementById("global-search");

  // A display preference for this tab, never an access or role check.
  const nameKey = "ampl-display-name";
  let displayName = "";
  const firstName = () => displayName.split(" ")[0];
  function setupDisplayName() {
    const dialog = document.getElementById("name-dialog");
    const form = document.getElementById("name-form");
    const input = document.getElementById("display-name");
    const cancel = document.getElementById("name-cancel");
    const chip = document.querySelector(".user-chip");
    const clean = value => value.trim().replace(/\s+/g, " ");
    function showName(name) {
      displayName = name;
      const words = name.split(" ");
      const initials = words.length > 1 ? [words[0], words.at(-1)] : words;
      chip.querySelector(".avatar").textContent = initials.map(word => Array.from(word)[0]).join("").toUpperCase();
      chip.querySelector("b").textContent = name;
      const showTitle = /^(?:aditya|aditya kanoria)$/i.test(name);
      chip.querySelector(".user-meta span").hidden = !showTitle;
      chip.title = "Change name";
      chip.setAttribute("aria-label", name + (showTitle ? ", Administrator" : "") + ", change name");
      const welcome = view.querySelector(".welcome em");
      if (welcome) welcome.textContent = firstName() + ".";
    }
    function ask() {
      cancel.hidden = !displayName;
      document.getElementById("name-heading").textContent = displayName ? "Change name" : "Welcome";
      form.querySelector("[type=submit] span").textContent = displayName ? "Save name" : "Open dashboard";
      input.value = displayName;
      input.setCustomValidity("");
      dialog.showModal();
      input.select();
    }
    chip.onclick = ask;
    cancel.onclick = () => dialog.close();
    dialog.oncancel = event => { if (!displayName) event.preventDefault(); };
    input.oninput = () => input.setCustomValidity("");
    form.onsubmit = event => {
      event.preventDefault();
      const name = clean(input.value);
      if (!/\p{L}/u.test(name)) {
        input.setCustomValidity("Enter your name to continue.");
        input.reportValidity();
        return;
      }
      showName(name);
      try { sessionStorage.setItem(nameKey, name); } catch { /* Keep the in-memory name. */ }
      dialog.close();
    };
    let saved = "";
    try { saved = clean(sessionStorage.getItem(nameKey) || ""); } catch { /* Storage disabled. */ }
    if (saved.length <= input.maxLength && /\p{L}/u.test(saved)) showName(saved);
    else ask();
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(v) {
    if (v === null || v === undefined || isNaN(v)) return "-";
    return Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });
  }
  function fmtSigned(v) {
    if (v === null || v === undefined || isNaN(v)) return "-";
    return (v > 0 ? "+" : "") + fmt(v);
  }
  function fmtPct(v) {
    if (v === null || v === undefined || isNaN(v)) return "-";
    return Number(v).toFixed(2) + "%";
  }
  function signedPct(v) {
    if (v === null || v === undefined || isNaN(v)) return "-";
    return (v > 0 ? "+" : "") + Number(v).toFixed(2) + "%";
  }
  function messageLoadingHTML() {
    return '<div class="message-loading">' +
      '<svg width="24" height="24" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">' +
      '<circle cx="4" cy="12" r="2" fill="currentColor">' +
      '<animate id="spinner_qFRN" begin="0;spinner_OcgL.end+0.25s" attributeName="cy" calcMode="spline" dur="0.6s" values="12;6;12" keySplines=".33,.66,.66,1;.33,0,.66,.33"></animate>' +
      '</circle>' +
      '<circle cx="12" cy="12" r="2" fill="currentColor">' +
      '<animate begin="spinner_qFRN.begin+0.1s" attributeName="cy" calcMode="spline" dur="0.6s" values="12;6;12" keySplines=".33,.66,.66,1;.33,0,.66,.33"></animate>' +
      '</circle>' +
      '<circle cx="20" cy="12" r="2" fill="currentColor">' +
      '<animate id="spinner_OcgL" begin="spinner_qFRN.begin+0.2s" attributeName="cy" calcMode="spline" dur="0.6s" values="12;6;12" keySplines=".33,.66,.66,1;.33,0,.66,.33"></animate>' +
      '</circle>' +
      '</svg>' +
      '</div>';
  }
  function badge(text, cls) {
    return '<span class="badge ' + cls + '">' + esc(text) + "</span>";
  }
  function statusBadge(s) {
    var map = {
      "Increased": "b-ok", "Decreased": "b-bad", "Unchanged": "b-navy",
      "New member": "b-plum", "Missing from Benpos": "b-warn",
      "Present": "b-navy", "Matched": "b-ok", "Unmatched": "b-warn",
      "Snapshot matched": "b-ok", "New - verify": "b-warn"
    };
    return badge(s, map[s] || "b-muted");
  }
  function greeting() {
    // Mumbai time (IST) regardless of the viewer's own timezone
    var h = parseInt(new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata", hour: "2-digit", hourCycle: "h23"
    }).format(new Date()), 10);
    if (h >= 5 && h < 12) return "Good morning";
    if (h >= 12 && h < 17) return "Good afternoon";
    if (h >= 17 && h < 21) return "Good evening";
    return "Good night";
  }
  function setHead(title, sub) {
    document.title = title + " · AMPL Capital";
  }

  /* ---------------- Overview ---------------- */
  function weeklyReport([prev,cur],metric) {
    const keys=[...new Set([...Object.keys(cur.groups),...Object.keys(prev.groups)])];
    function row(label,a,b){
      const delta=a==null || b==null ? null : b-a;
      return `<tr><td class="row-title">${esc(label)}</td><td>${fmt(a)}</td><td>${fmt(b)}</td>
        <td><span class="week-delta ${delta>0?'gain':delta<0?'loss':''}">${fmtSigned(delta)}</span></td></tr>`;
    }
    keys.sort((a,b)=>(cur.groups[b]?.[metric]||0)-(cur.groups[a]?.[metric]||0));
    return `<div class="table-wrap"><table><thead><tr><th>Category</th><th>${esc(prev.date)}</th><th>${esc(cur.date)}</th><th>Change</th></tr></thead>
      <tbody>${keys.map(k=>row((cur.groups[k]||prev.groups[k]).label,prev.groups[k]?.[metric],cur.groups[k]?.[metric])).join("")}</tbody>
      <tfoot>${row("Total",prev[metric],cur[metric])}</tfoot></table></div>`;
  }

  function renderOverview() {
    var o = D.overview, m = D.meta;
    setHead("Benpose Overview", "Reporting " + m.reportingDate);
    var hasComparison = Boolean(m.previousDate && m.previousDate !== m.reportingDate);
    const weeks=D.weeks || [];
    const historic=!hasComparison && weeks.length===2;
    var netBadge = o.netChange >= 0 ? 'green' : 'red';
    var netText = fmtSigned(o.netChange);
    var valBadge = o.validation === 'PASS' ? 'green' : 'red';
    var cards = [
      {title:"Holders", value:fmt(o.holders)},
      {title:"Shares", value:fmt(o.shares)},
      {title:"Net Change", value:hasComparison ? fmtSigned(o.netChange) : "—", note:hasComparison ? (o.netChange === 0 ? "No net change" : o.netChange > 0 ? "Net increase this week" : "Net decrease this week") : "Available after next report", badgeColor:hasComparison ? netBadge : "teal", badgeText:hasComparison ? netText : "Awaiting"},
      {title:"New Shareholders", value:hasComparison ? fmt(o.newCount) : "—", note:hasComparison ? "Newly identified this week" : "Available after next report", badgeColor:"teal", badgeText:hasComparison ? fmt(o.newCount) + " new" : "Awaiting"},
      {title:"Exited Shareholders", value:hasComparison ? fmt(o.exitedCount) : "—", note:hasComparison ? "Exited this week" : "Available after next report", badgeColor:hasComparison ? "red" : "teal", badgeText:hasComparison ? fmt(o.exitedCount) + " exited" : "Awaiting"},
      {title:"Curated Groups", value:fmt(o.privateHoldings)},
      {title:"Validation", value:hasComparison ? o.validation : "Pending", note:hasComparison ? o.matched.toLocaleString("en-IN") + " records reconciled" : "Available after next report", badgeColor:hasComparison ? valBadge : "teal", badgeText:hasComparison ? o.validation : "Awaiting"}
    ];
    if(historic){
      const [prev,current]=weeks;
      const equal=weeks.every(w=>w.shares===o.shares);
      cards[2]={title:"Share change",value:fmtSigned(current.shares-prev.shares),note:"Latest week",badgeColor:"green",badgeText:"Shares"};
      cards[3]={title:"Record change",value:fmtSigned(current.records-prev.records),note:"Latest week",badgeColor:"slate",badgeText:"Register rows"};
      cards[4]={title:"Previous records",value:fmt(prev.records),note:prev.date,badgeColor:"slate",badgeText:"Register rows"};
      cards[6]={title:"Share totals",value:equal?"Equal":"Changed",note:"Both reports",badgeColor:"green",badgeText:"2 reports"};
    }
    function positionCard(c, index) {
      const ratio = o.shares > 0 && o.privateHoldings != null ? o.privateHoldings / o.shares : null;
      const notes = [
        "Shareholder records",
        "Total shares in the register",
        ratio === null ? "Shares in tracked public groups" : fmtPct(ratio * 100) + " of all shares"
      ];
      const symbols = [
        '<circle cx="9" cy="7" r="3"/><path d="M2 20v-2q0-5 7-5t7 5v2M16 4q6 3 0 6m2 4q4 1 4 6"/>',
        '<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
        '<path d="M10 3a9 9 0 1 0 11 11H10zM14 2v8h8a10 10 0 0 0-8-8z"/>'
      ];
      return '<article class="position-card"><canvas class="tile-wave" width="300" height="180" aria-hidden="true"></canvas><h3><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">' +
        symbols[index] + '</svg>' + esc(c.title) + '</h3><strong>' + esc(c.value) + '</strong><span>' + esc(notes[index]) + '</span></article>';
    }

    function renderMetric(c) {
      return '<div class="overview-stat-card comparison-metric">' +
        '<div class="stat-row">' +
          '<div class="stat-body">' +
            '<div class="stat-label">' + esc(c.title) + '</div>' +
            '<div class="stat-value">' + esc(c.value) + '</div>' +
            '<div class="stat-note">' + esc(c.note) + '</div>' +
          '</div>' +
          '<div class="stat-badge ' + c.badgeColor + '">' +
            '<span class="badge-dot"></span>' + esc(c.badgeText) +
          '</div>' +
        '</div>' +
        '</div>';
    }
    var primaryHtml = cards.filter(function(c){return ["Holders", "Shares", "Curated Groups"].includes(c.title);}).map(positionCard).join("");
    var comparisonHtml = cards.filter(function(c){return !["Holders", "Shares", "Curated Groups"].includes(c.title);}).map(renderMetric).join("");

    comparisonHtml += '<button type="button" class="overview-stat-card comparison-metric close-range"></button>';

    function moveTable(rows, emptyMsg) {
      if (!rows.length) return '<div class="empty"><b>No movement</b>' + esc(emptyMsg) + "</div>";
      var h = '<div class="table-wrap"><table><thead><tr><th>Group</th><th>Previous</th><th>Current</th><th>Change</th></tr></thead><tbody>';
      rows.forEach(function (r) {
        h += "<tr><td class=\"row-title\">" + esc(r.group) + "</td><td>" + fmt(r.previous) +
          "</td><td>" + fmt(r.current) + '</td><td><span class="' + (r.change > 0 ? "yes" : r.change < 0 ? "due-overdue" : "") +
          (r.change !== 0 && Math.abs(r.change) === MAX_ABS_CHANGE ? " hl-max-change" : "") +
          '">' + fmtSigned(r.change) + "</span></td></tr>";
      });
      return h + "</tbody></table></div>";
    }

    var own = D.ownership.map(function (r) {
      return "<tr><td class=\"row-title\">" + esc(r.group) + "</td><td>" + fmt(r.previous) +
        "</td><td>" + fmt(r.current) + "</td><td>" + fmtSigned(r.change) +
        "</td><td>" + fmtPct(r.prevPct) + "</td><td>" + fmtPct(r.currPct) + "</td></tr>";
    }).join("");

    var newHtml = "";
    if (o.newInvestors && o.newInvestors.length) {
      newHtml = '<div class="card"><h3>Newly identified shareholders</h3><div class="card-sub">' +
        o.newInvestors.length + ' new this week</div><div class="table-wrap"><table><thead><tr><th>Name</th><th>Shares</th><th>Category</th></tr></thead><tbody>' +
        o.newInvestors.map(function (n) {
          return "<tr><td class=\"row-title\">" + esc(n.name) + "</td><td>" + fmt(n.shares) + "</td><td>" + esc(n.category) + "</td></tr>";
        }).join("") + "</tbody></table></div></div>";
    }

    // All groups with positive/negative change (no top-N limitation), derived
    // from the full ownership payload already on the page.
    var _ownGroups = (D.ownership || []).filter(function (r) { return r.group !== "Grand Total"; });
    var incAll = _ownGroups.filter(function (r) { return r.change > 0; })
      .sort(function (a, b) { return b.change - a.change; });
    var decAll = _ownGroups.filter(function (r) { return r.change < 0; })
      .sort(function (a, b) { return a.change - b.change; });
    // Single highlight across BOTH panels: largest ABSOLUTE weekly change
    // (ties highlight every tied change number). Recomputed on every render
    // from the current payload, so it tracks reporting-date/data changes.
    var MAX_ABS_CHANGE = 0;
    incAll.concat(decAll).forEach(function (r) {
      var a = Math.abs(r.change);
      if (a > MAX_ABS_CHANGE) MAX_ABS_CHANGE = a;
    });

    view.innerHTML =
      '<div class="view-head"><h2 class="welcome">' + greeting() + ', <em dir="auto">' + esc(firstName()) + '.</em></h2></div>' +
      '<section class="overview-metrics" aria-label="Shareholding summary">' +
        '<div class="metric-section-head"><span>Current position</span><span>As of ' + esc(m.reportingDate) + '</span></div>' +
        '<div class="overview-metric-row overview-primary-row">' + primaryHtml + '</div>' +
        '<div class="metric-section-head comparison-section-head"><span>Week-on-week</span><span class="comparison-head-actions"><span>' + (hasComparison ? esc(m.previousDate) + ' → ' + esc(m.reportingDate) : historic ? esc(weeks[0].date+' to '+weeks[1].date) : 'Awaiting next Benpose report') + '</span><button class="metric-toggle" id="comparison-toggle" type="button" aria-expanded="' + (getComparisonTilesVisible() ? 'true' : 'false') + '" aria-controls="comparison-tiles">' + (getComparisonTilesVisible() ? 'Hide tiles' : 'Show tiles') + '</button></span></div>' +
        '<div class="comparison-collapse" id="comparison-tiles" data-collapsed="' + (!getComparisonTilesVisible()) + '"><div class="comparison-collapse-inner"><div class="overview-metric-row overview-comparison-row">' + comparisonHtml + '</div></div></div>' +
      '</section>' +
      (hasComparison ?
        '<div class="note-box">Validation <b>' + esc(o.validation) + "</b> — " + fmt(o.matched) +
        " records matched across both files" +
        (D.capRefErrors ? " · Cap table Grand Total % shows #REF! in source (flagged, excluded)" : "") + ".</div>" +
        '<div class="inc-dec-grid">' +
        '<div class="card"><h3>Increases</h3><div class="card-sub">All groups with increased holdings this week</div>' + moveTable(incAll, "No group increased this week.") + "</div>" +
        '<div class="card"><h3>Decreases</h3><div class="card-sub">All groups with reduced holdings this week</div>' + moveTable(decAll, "No group decreased this week.") + "</div>" +
        "</div>" +
        '<div class="card"><h3>Ownership Comparison</h3><div class="card-sub">Previous (' + esc(m.previousDate) + ") vs current (" + esc(m.reportingDate) + ')</div>' +
        '<div class="table-wrap"><table><thead><tr><th>Group</th><th>Previous</th><th>Current</th><th>Change</th><th>Previous %</th><th>Current %</th></tr></thead><tbody>' +
        own + "</tbody></table></div></div>" + newHtml :
        '<div class="note-box comparison-empty">Week-on-week movement, ownership comparison, and validation will appear after the next Benpose report is added.</div>');
    view.querySelector(".comparison-empty")?.remove();
    // Only the latest reporting interval is shown here.
    view.querySelectorAll(".weekly-report, .overview-metrics ~ .grid-2, .overview-metrics ~ .card").forEach(function(el){el.remove();});
    const panel=document.createElement("section");
    panel.className="card weekly-report";
    panel.innerHTML='<div class="week-head"><div><h3>Latest holding changes</h3><p>Loading latest report comparison…</p></div></div><div class="weekly-data"></div>';
    view.append(panel);
    fetchJson("/api/db/latest-account-changes").then(function(result) {
      if (!panel.isConnected) return;
      var heading=panel.querySelector(".week-head p");
      var content=panel.querySelector(".weekly-data");
      if (!result.available) {
        heading.textContent=result.reason;
        return;
      }
      heading.textContent=result.previousDate+' → '+result.currentDate+' · Matched depository accounts · Changes in reported holdings';
      if (!result.changes.length) {
        content.innerHTML='<p>No changes found among uniquely matched accounts.</p>';
        return;
      }
      var sort = document.createElement("button");
      sort.type="button"; sort.className="btn small latest-sort";
      sort.setAttribute("aria-label","Sort changes by size");
      panel.querySelector(".week-head").appendChild(sort);
      var largestFirst = true;
      function paintLatest() {
      sort.textContent = largestFirst ? "Largest first ↓" : "Smallest first ↑";
      var ordered = result.changes.slice().sort(function(a,b) {
        return Number(b.change > 0) - Number(a.change > 0) ||
          (largestFirst ? -1 : 1) * (Math.abs(a.change)-Math.abs(b.change)) || a.name.localeCompare(b.name);
      });
      content.innerHTML='<div class="table-wrap"><table><thead><tr><th>Shareholder</th><th>Previous shares</th><th>Current shares</th><th>Change</th></tr></thead><tbody>'+
        ordered.map(function(r) {
          return '<tr><td class="row-title">'+esc(r.name)+'</td><td>'+fmt(r.previous)+'</td><td>'+fmt(r.current)+
            '</td><td><span class="'+(r.change>0 ? 'yes' : 'due-overdue')+'">'+fmtSigned(r.change)+'</span></td></tr>';
        }).join('')+'</tbody></table></div><p>Only uniquely matched accounts are included. Changes are not confirmed trades and do not give transaction dates.</p>';
      }
      sort.onclick = function() { largestFirst = !largestFirst; paintLatest(); };
      paintLatest();
    }).catch(function() {
      if (panel.isConnected) panel.querySelector(".week-head p").textContent="Could not load the latest report comparison.";
    });
    const tools = document.createElement("div");
    tools.className = "spacer register-tools";
    tools.innerHTML = '<button class="btn">Data Integrity Centre</button><button class="btn">Smart Alerts</button><button class="btn primary">BO Upload Centre</button>';
    view.querySelector(".view-head").append(tools);
    Array.from(tools.children).forEach((btn,i) => btn.onclick = () => openRegisterTool(i,btn.textContent,weeks));
    view.querySelectorAll(".tile-wave").forEach(startTileWave);
    var comparisonToggle = document.getElementById("comparison-toggle");
    var comparisonPanel = document.getElementById("comparison-tiles");
    comparisonPanel.inert = comparisonToggle.getAttribute("aria-expanded") !== "true";
    setupClosingRange(comparisonPanel.querySelector(".close-range"), m.reportingDate);
    comparisonToggle.addEventListener("click", function () {
      var expanded = comparisonToggle.getAttribute("aria-expanded") === "true";
      comparisonToggle.setAttribute("aria-expanded", String(!expanded));
      comparisonToggle.textContent = expanded ? "Show tiles" : "Hide tiles";
      comparisonPanel.inert = expanded;
      comparisonPanel.setAttribute("data-collapsed", String(expanded));
      try { localStorage.setItem("ampl-overview-comparison-tiles-visible", String(!expanded)); } catch (e) {}
    });
  }

  function startTileWave(canvas, index) {
    canvas.addEventListener("webglcontextlost", function(event) { event.preventDefault(); canvas.classList.add("fallback"); });
    canvas.addEventListener("webglcontextrestored", function() { canvas.classList.remove("fallback"); startTileWave(canvas,index); }, {once:true});
    const gl=canvas.getContext("webgl",{alpha:false,depth:false,antialias:false,preserveDrawingBuffer:true});
    if(!gl){canvas.classList.add("fallback");return;}
    const program=gl.createProgram();
    function attach(type,source){const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);gl.attachShader(program,shader);gl.deleteShader(shader);}
    attach(gl.VERTEX_SHADER,`attribute vec2 point; varying vec2 uv; void main(){uv=point*.5+.5;gl_Position=vec4(point,0.,1.);}`);
    attach(gl.FRAGMENT_SHADER,`precision highp float; varying vec2 uv; uniform float t; uniform float motion; uniform vec3 base;
vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 permute(vec4 x) { return mod289(((x*34.0)+1.0)*x); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

float snoise(vec3 v) {
  const vec2 C = vec2(1.0/6.0, 1.0/3.0);
  const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 i  = floor(v + dot(v, C.yyy));
  vec3 x0 = v - i + dot(i, C.xxx);
  vec3 g = step(x0.yzx, x0.xyz);
  vec3 l = 1.0 - g;
  vec3 i1 = min(g.xyz, l.zxy);
  vec3 i2 = max(g.xyz, l.zxy);
  vec3 x1 = x0 - i1 + C.xxx;
  vec3 x2 = x0 - i2 + C.yyy;
  vec3 x3 = x0 - D.yyy;
  i = mod289(i);
  vec4 p = permute(permute(permute(i.z + vec4(0.0, i1.z, i2.z, 1.0)) + i.y + vec4(0.0, i1.y, i2.y, 1.0)) + i.x + vec4(0.0, i1.x, i2.x, 1.0));
  float n_ = 0.142857142857;
  vec3 ns = n_ * D.wyz - D.xzx;
  vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
  vec4 x_ = floor(j * ns.z);
  vec4 y_ = floor(j - 7.0 * x_);
  vec4 x = x_ *ns.x + ns.yyyy;
  vec4 y = y_ *ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4(x.xy, y.xy);
  vec4 b1 = vec4(x.zw, y.zw);
  vec4 s0 = floor(b0)*2.0 + 1.0;
  vec4 s1 = floor(b1)*2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw*sh.xxyy;
  vec4 a1 = b1.xzyw + s1.xzyw*sh.zzww;
  vec3 p0 = vec3(a0.xy,h.x);
  vec3 p1 = vec3(a0.zw,h.y);
  vec3 p2 = vec3(a1.xy,h.z);
  vec3 p3 = vec3(a1.zw,h.w);
  vec4 norm = taylorInvSqrt(vec4(dot(p0,p0), dot(p1,p1), dot(p2, p2), dot(p3,p3)));
  p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
  vec4 m = max(0.6 - vec4(dot(x0,x0), dot(x1,x1), dot(x2,x2), dot(x3,x3)), 0.0);
  m = m * m;
  return 42.0 * dot(m*m, vec4(dot(p0,x0), dot(p1,x1), dot(p2,x2), dot(p3,x3)));
}


    void main(){
      vec2 p;
      if(motion<.5){p=vec2(uv.x-.33*t,uv.y-.40*uv.x);p.y+=.34*sin(p.x*5.+t*.35);}
      else if(motion<1.5){p=vec2(uv.x*1.35,uv.y-.48*t);p.x+=.36*sin(p.y*4.+uv.x*2.+t*.45);}
      else {float angle=.58*t;p=mat2(cos(angle),sin(angle),-sin(angle),cos(angle))*((uv-vec2(.66,.5))*vec2(1.45,1.));p.y+=.18*sin(5.*length(p)-t*1.6);}
      vec3 color=base;
      for(int i=0;i<4;i++){float k=float(i);float n=snoise(vec3(p*vec2(.85,1.55)+vec2(0.,k*3.),t*.19+k));vec3 tint=mix(vec3(.01,.56,.54),vec3(.84,1.,.97),mod(k,2.));color=mix(color,tint,pow(smoothstep(-.68,.72,n),2.));}
      gl_FragColor=vec4(color,1.);
    }`);
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)){gl.deleteProgram(program);canvas.classList.add("fallback");return;}
    gl.useProgram(program);
    const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);
    const point=gl.getAttribLocation(program,"point");gl.enableVertexAttribArray(point);gl.vertexAttribPointer(point,2,gl.FLOAT,false,0,0);
    gl.uniform1f(gl.getUniformLocation(program,"motion"),index);
    gl.uniform3fv(gl.getUniformLocation(program,"base"),index===1?[0,.28,.28]:[.66,.92,.89]);
    const time=gl.getUniformLocation(program,"t"),reduced=matchMedia("(prefers-reduced-motion: reduce)");
    let last=-Infinity;
    function draw(now){
      if(!canvas.isConnected||gl.isContextLost()){gl.deleteBuffer(buffer);gl.deleteProgram(program);gl.getExtension("WEBGL_lose_context")?.loseContext();return;}
      if(last===-Infinity||(!reduced.matches&&now-last>=32)){gl.uniform1f(time,now*.000225+index*6);gl.drawArrays(gl.TRIANGLES,0,3);last=now;}
      requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);
  }

  function setupClosingRange(tile, report) {
    const key = "ampl.daily-closes.v1";
    const date = new Date(report + (/^\d{4}-/.test(report) ? "T00:00:00Z" : " 00:00 UTC"));
    if (isNaN(date)) { tile.textContent = "Closing range unavailable"; return; }
    // Use the two Friday–Thursday periods completed by the reporting date.
    date.setUTCDate(date.getUTCDate() - (date.getUTCDay()+3)%7);
    const day = offset => new Date(date.getTime()+offset*86400000).toISOString().slice(0,10);
    const label = iso => new Date(iso).toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"});
    const periods = [0,-7].map(end => [-6,-3,-2,-1,0].map(i=>day(end+i)));
    const title = days => label(days[0])+" – "+label(days[4]);
    const price = n => "₹"+n.toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2});
    // AMPL Capital, BSE 539598 (INE727C01024). Unadjusted closes in INR.
    const closes = {
      "2026-12-04":31.66, "2026-12-07":30.98, "2026-12-08":31.23,
      "2026-12-09":31.07, "2026-12-10":31.44, "2026-12-11":32.50,
      "2026-12-14":32.75, "2026-12-15":33.00, "2026-12-16":32.57,
      "2026-12-17":32.24, "2026-12-18":32.17
    };
    const complete = periods.flat().every(d=>d in closes);
    function read() {
      try { return {...JSON.parse(localStorage.getItem(key)), ...closes}; }
      catch { return closes; }
    }
    function render() {
      const data = read();
      const values = periods.map(days=>days.map(d=>data[d]).filter(n=>Number.isFinite(n) && n>0));
      const [now,prior] = values.map(v=>v.at(-1));
      const delta = now && prior ? (now/prior-1)*100 : null;
      const range = v => v.length ? price(Math.min(...v))+' – '+price(Math.max(...v)) : '—';
      const change = delta === null ? 'Add daily closes' :
        (delta > 0 ? '+' : '') + delta.toFixed(2) + '%';
      tile.innerHTML = '<span class="close-head"><span class="stat-label">Closing price range</span><span class="close-arrow" aria-hidden="true">↗</span></span>' +
        '<span class="close-current-date">'+title(periods[0])+'</span>' +
        '<strong class="close-current">'+range(values[0])+'</strong>' +
        '<span class="close-previous">Previous <b>'+range(values[1])+'</b></span>' +
        '<span class="close-footer"><span>'+(now ? 'Last close '+price(now) : 'Prices unavailable')+'</span><span class="close-change '+(delta===null?'empty':delta<0?'negative':'')+'">'+change+'</span></span>';

    }
    render();
    tile.onclick = () => {
      const data=read();
      const dialog=document.createElement("dialog");
      dialog.className="close-editor";
      dialog.innerHTML='<form><h2>Daily closing prices</h2><p>AMPL Capital · BSE 539598 · <a href="https://stockanalysis.com/quote/bom/539598/history/" target="_blank" rel="noopener noreferrer">Stock Analysis</a></p>' +
        (complete ? '' : '<p>Enter missing closes in ₹. Leave holidays blank. Manual entries are saved in this browser only.</p>') + '<div>'+
        periods.map(days=>'<fieldset><legend>'+title(days)+'</legend>'+days.map(d=>
          '<label>'+label(d)+'<input name="'+d+'" type="number" min="0.01" step="0.01" placeholder="—"></label>').join("")+'</fieldset>').join("")+
        '</div><p role="alert"></p><footer><button type="button" class="btn">Cancel</button><button class="btn primary">Save prices</button></footer></form>';
      document.body.append(dialog);
      dialog.querySelectorAll("input").forEach(input=>{
        input.readOnly=input.name in closes;
        input.value=input.readOnly ? closes[input.name].toFixed(2) : data[input.name]??"";
      });
      if (complete) {
        dialog.querySelector("button").textContent="Close";
        dialog.querySelector(".primary").remove();
      }
      dialog.querySelector("button").onclick=()=>dialog.close();
      dialog.onclose=()=>dialog.remove();
      dialog.querySelector("form").onsubmit=e=>{
        e.preventDefault();
        const updated=read();
        for(const [d,v] of new FormData(e.target)) {
          if(d in closes) continue;
          if(v) updated[d]=Number(v);
          else delete updated[d];
        }
        try { localStorage.setItem(key,JSON.stringify(updated)); }
        catch { dialog.querySelector("[role=alert]").textContent="Could not save prices in this browser."; return; }
        render();
        dialog.close();
      };
      dialog.showModal();
    };
  }

  function getComparisonTilesVisible() {
    try { return localStorage.getItem("ampl-overview-comparison-tiles-visible") !== "false"; }
    catch (e) { return true; }
  }

  /* ---------------- Private Lists ---------------- */
  var groupSort = { key: "current", dir: -1 }; // default: highest current holding first

  function groupRow(g) {
    var chg = g.memberHoldingChange;
    return '<tr tabindex="0" aria-haspopup="dialog" data-group="' + esc(g.name) + '" style="cursor:pointer"><td class="row-title">' + esc(g.name) +
      "</td><td>" + fmt(g.previous) + "</td><td>" + fmt(g.current) + "</td><td>" +
      '<span class="' + (chg > 0 ? "yes" : chg < 0 ? "due-overdue" : "") + '">' + (chg == null ? "—" : fmtSigned(chg)) + "</span>" +
      (chg == null ? "" : '<small class="group-movement-detail">+' + fmt(g.memberIncreases) + ' increased · −' + fmt(g.memberDecreases) + ' decreased</small>') + "</td><td>" +
      fmtPct(g.currPct) + "</td><td>" + fmt(g.membersCount != null ? g.membersCount : g.members.length) + '</td><td style="text-align:right;color:var(--plum)">Open ›</td></tr>';
  }

  function groupSortVal(g, key) {
    if (key === "name") return g.name;
    if (key === "previous") return g.previous;
    if (key === "current") return g.current;
    if (key === "change") return g.memberHoldingChange ?? null;
    if (key === "pct") return g.currPct;
    if (key === "members") return g.membersCount != null ? g.membersCount : g.members.length;
    return g.current;
  }

  function paintGroups() {
    var tbody = document.getElementById("groups-body");
    if (!tbody) return;
    var key = groupSort.key, dir = groupSort.dir;
    var sorted = D.groups.slice().sort(function (a, b) {
      var va = groupSortVal(a, key), vb = groupSortVal(b, key);
      if (va === null || va === undefined) return vb === null || vb === undefined ? 0 : 1; // nulls last
      if (vb === null || vb === undefined) return -1;
      if (typeof va === "string") return dir * va.localeCompare(vb);
      return dir * (va - vb);
    });
    tbody.innerHTML = sorted.map(groupRow).join("");
    document.querySelectorAll("#view th[data-sort]").forEach(function (th) {
      var ind = th.querySelector(".sort-ind");
      if (!ind) return;
      ind.textContent = th.getAttribute("data-sort") === key ? (dir > 0 ? "▲" : "▼") : "↕";
      th.classList.toggle("sorted", th.getAttribute("data-sort") === key);
    });
  }

  function groupActions(row, x, y) {
    const name = row.dataset.group;
    const menu = document.createElement("dialog");
    menu.className = "member-context-menu group-actions";
    menu.setAttribute("aria-label", "Group actions for " + name);
    menu.innerHTML = `<div class="member-context-head"><span>GROUP ACTIONS</span><strong>${esc(name)}</strong></div>
      <div class="member-context-actions">
      <button data-action="rename">Rename</button><button data-action="merge">Merge into…</button>
      <button data-action="delete" class="remove-member-action">Delete</button></div>`;
    document.body.append(menu);
    menu.onclose = () => menu.remove();
    menu.showModal();
    menu.style.left = Math.max(8, Math.min(x, innerWidth-menu.offsetWidth-10)) + "px";
    menu.style.top = Math.max(8, Math.min(y, innerHeight-menu.offsetHeight-10)) + "px";
    menu.onclick = e => {
      if (e.target === menu) return menu.close();
      const action = e.target.dataset.action;
      if (!action) return;
      menu.close();
      const dlg = document.createElement("dialog");
      dlg.className = "group-confirm";
      const verb = {rename:"Rename",merge:"Merge",delete:"Delete"}[action];
      const choices = D.groups.filter(g=>g.name!==name).map(g=>`<option value="${esc(g.name)}"></option>`).join("");
      const field = action==="rename" ? `<label>New group name<input name="target" required maxlength="100" value="${esc(name)}"></label>` :
        action==="merge" ? `<label>Move all members into<input name="target" role="combobox" aria-expanded="false" aria-controls="group-destinations" placeholder="Search for a group…" autocomplete="off" required></label><div id="group-destinations" role="listbox" hidden></div>` : "";
      dlg.innerHTML = `<form><h3>${verb} “${esc(name)}”?</h3>${field}
        <p>${action==="delete" ? "Members return to Public. Their shares and records are kept." :
        action==="merge" ? "The original group will be removed. All holdings move to the selected group." : "Members and holdings stay together."}
        This applies across all reporting dates.</p>
        <div role="alert" class="form-error"></div><div class="modal-actions">
        <button type="button" class="btn small">Cancel</button>
        <button type="submit" class="btn small primary ${action}">${verb} group</button></div></form>`;
      document.body.append(dlg);
      dlg.onclose = () => dlg.remove();
      dlg.showModal();
      const form = dlg.querySelector("form");
      form.querySelector("button").onclick = () => dlg.close();
      if (action==="rename") form.elements.target.select();
      if (action==="merge") {
        const input=form.elements.target;
        const list=dlg.querySelector("#group-destinations");
        const groups=D.groups.map(g=>g.name).filter(g=>g!==name);
        function hide(){list.hidden=true;input.setAttribute("aria-expanded","false");}
        function draw(){
          const matches=groups.filter(g=>g.toLowerCase().includes(input.value.trim().toLowerCase()));
          list.innerHTML=matches.map(g=>`<button type="button" role="option">${esc(g)}</button>`).join("") || '<div class="picker-empty">No matching groups</div>';
          list.hidden=false;input.setAttribute("aria-expanded","true");
          list.querySelectorAll("button").forEach((b,i)=>b.onclick=()=>{input.value=matches[i];input.setCustomValidity("");hide();input.focus();});
        }
        input.addEventListener("focus",()=>{if(!groups.includes(input.value))draw();});
        input.addEventListener("click",()=>{if(list.hidden)draw();});
        input.addEventListener("input",()=>{input.setCustomValidity("");draw();});
        input.addEventListener("keydown",e=>{
          if(e.key==="Escape"&&!list.hidden){e.preventDefault();e.stopPropagation();hide();}
          if(e.key==="ArrowDown"&&!list.hidden){e.preventDefault();list.querySelector("button")?.focus();}
        });
        list.addEventListener("keydown",e=>{
          if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();(e.key==="ArrowDown"?document.activeElement.nextElementSibling:document.activeElement.previousElementSibling)?.focus();}
          if(e.key==="Escape"){e.stopPropagation();hide();input.focus();}
        });
        dlg.addEventListener("focusout",()=>setTimeout(()=>{if(!list.contains(document.activeElement)&&document.activeElement!==input)hide();},0));
      }
      form.onsubmit = async e => {
        e.preventDefault();
        if (action==="merge" && !D.groups.some(g=>g.name!==name && g.name===form.elements.target.value)) {
          form.elements.target.setCustomValidity("Choose an existing group.");
          form.elements.target.reportValidity();
          return;
        }
        const buttons = form.querySelectorAll("button");
        buttons.forEach(b=>b.disabled=true);
        dlg.oncancel = ev=>ev.preventDefault();
        try {
          const response = await fetch("/api/db/group-action", {method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({action,name,target:new FormData(form).get("target"),confirmed:true})});
          const result = await response.json();
          if (!response.ok || !result.ok) throw new Error(result.error || "Unable to save changes.");
          try {
            const prefix="ampl:pinned-members:";
            const pins=g=>JSON.parse(localStorage.getItem(prefix+g)||"[]");
            if (result.target) localStorage.setItem(prefix+result.target,JSON.stringify([...new Set([...pins(result.target),...pins(name)])]));
            localStorage.removeItem(prefix+name);
          } catch (_) {}
          dlg.close();
          const feedback=document.createElement("div");
          feedback.className="toast group-feedback";
          const titles={delete:"Group deleted",merge:"Groups merged",rename:"Group renamed"};
          const details={delete:name+" members returned to Public.",merge:name+" moved into "+result.target+".",rename:name+" is now "+result.target+"."};
          feedback.innerHTML=`<span class="feedback-check" aria-hidden="true">✓</span><span><strong>${esc(titles[action])}</strong><small>${esc(details[action])}</small></span><button type="button" aria-label="Dismiss">×</button>`;
          document.getElementById("toasts").append(feedback);
          feedback.querySelector("button").onclick=()=>feedback.remove();
          setTimeout(()=>feedback.remove(),5500);
          clearFetchCachePrefix("/api/db/");
          try {
            const fresh=await fetchJson("/api/db/overview");
            D=fresh;
            document.getElementById("side-foot-date").textContent=D.meta.reportingDate.replace(/-/g," ");
          } catch (_) {
            toast("Group saved. Refresh the dashboard to update totals.", true);
          }
          renderPrivate();
        } catch (error) {
          form.querySelector("[role=alert]").textContent=error.message;
          buttons.forEach(b=>b.disabled=false);
          dlg.oncancel=null;
        }
      };
    };
  }

  function withReportedBalance(group) {
    if (group.memberComparisonDate) {
      const d = new Date(group.memberComparisonDate + "T00:00:00Z");
      return {...group, previous:group.matchedPrevious ?? null,
        reportedDate:d.toLocaleDateString("en-GB",{day:"2-digit",month:"short",year:"numeric",timeZone:"UTC"}).replace(/ /g,"-"),
        prevPct:null};
    }
    if (D.weeks?.length !== 2 || D.meta.previousDate !== D.meta.reportingDate ||
        D.weeks[1].date !== D.meta.reportingDate) return group;
    const prev = D.weeks[0];
    const previous = prev.groups[group.name.toLowerCase()]?.shares ?? null;
    return {...group, previous, reportedDate: prev.date,
      prevPct: previous === null || !prev.shares ? null : previous / prev.shares * 100};
  }

  function renderPrivate() {
    setHead("Public Groups", "Reporting " + (D ? D.meta.reportingDate : ""));
    fetchJson("/api/db/groups").then(function (res) {
      D.groups = res.groups.map(withReportedBalance);

    view.innerHTML =
      '<div class="view-head"><div><h2>Public Groups</h2><p>Net change combines member holding increases and decreases, excluding group membership edits. Reported changes do not confirm trades. A dash means a complete comparison is unavailable.</p></div><div class="spacer"><button class="btn primary" id="create-group-btn" type="button">+ Add New Group</button></div></div>' +
      '<div class="card"><h3>Tracked Groups</h3><div class="card-sub">' + D.groups.length + ' lists · Comparing current members with the previous available Friday report · Click a column heading to sort</div>' +
      '<div class="table-wrap"><table><thead><tr>' +
      '<th data-sort="name" style="cursor:pointer">Group <span class="sort-ind">↕</span></th>' +
      '<th data-sort="previous" style="cursor:pointer" title="Previous holdings of current members">Previous members <span class="sort-ind">↕</span></th>' +
      '<th data-sort="current" style="cursor:pointer">Current <span class="sort-ind">↕</span></th>' +
      '<th data-sort="change" style="cursor:pointer">Net Change <span class="sort-ind">↕</span></th>' +
      '<th data-sort="pct" style="cursor:pointer">Current % <span class="sort-ind">↕</span></th>' +
      '<th data-sort="members" style="cursor:pointer">Members <span class="sort-ind">↕</span></th><th></th></tr></thead><tbody id="groups-body">' +
      "</tbody></table></div></div>";

    var tbody = document.getElementById("groups-body");
    document.getElementById("create-group-btn").addEventListener("click", openCreateGroupModal);
    tbody.addEventListener("contextmenu", e => {
      const row=e.target.closest("tr[data-group]");
      if (!row) return;
      e.preventDefault();
      groupActions(row,e.clientX,e.clientY);
    });
    tbody.addEventListener("keydown", e => {
      if (e.key==="Enter") e.target.click();
      if (e.shiftKey && e.key==="F10") {
        e.preventDefault();
        const box=e.target.getBoundingClientRect();
        groupActions(e.target,box.left+20,box.bottom);
      }
    });
    tbody.addEventListener("click", function (e) {
      var tr = e.target.closest ? e.target.closest("tr[data-group]") : null;
      if (tr) renderGroup(tr.getAttribute("data-group"));
    });
    document.querySelectorAll("#view th[data-sort]").forEach(function (th) {
      th.addEventListener("click", function () {
        var k = th.getAttribute("data-sort");
        if (groupSort.key === k) groupSort.dir = -groupSort.dir;
        else { groupSort.key = k; groupSort.dir = (k === "name" ? 1 : -1); }
        paintGroups();
      });
    });
    paintGroups();
    }).catch(function (e) { dbErrorView(e.message); });
  }

  function openCreateGroupModal() {
    var old = document.getElementById("create-group-overlay");
    if (old) old.remove();
    var returnFocus = document.activeElement;
    var appRoot = document.querySelector(".app");
    var previousInert = appRoot ? appRoot.inert : false;
    var previousOverflow = document.body.style.overflow;
    var ov = document.createElement("div");
    ov.id = "create-group-overlay";
    ov.className = "modal-wrap";
    ov.innerHTML =
      '<div class="modal create-group-modal" role="dialog" aria-modal="true" aria-labelledby="create-group-title">' +
      '<div class="modal-head"><h3 id="create-group-title">Add New Group</h3><p class="m-sub">Create a public group, then open it to add shareholders.</p></div>' +
      '<form id="create-group-form"><div class="modal-body"><div class="field"><label for="new-group-name">Group name</label><input id="new-group-name" name="name" type="text" maxlength="100" required autocomplete="off" placeholder="Enter group name"></div>' +
      '<div class="field"><label for="new-group-description">Description <span class="optional-label">Optional</span></label><textarea id="new-group-description" name="description" rows="3" maxlength="500" placeholder="Add a short note about this group"></textarea></div><div id="create-group-error" class="form-error" role="alert"></div></div>' +
      '<div class="modal-actions"><button class="btn small" id="create-group-cancel" type="button">Cancel</button><button class="btn small primary" id="create-group-save" type="submit">Create Group</button></div></form></div>';
    document.body.appendChild(ov);
    if (appRoot) appRoot.inert = true;
    document.body.style.overflow = "hidden";
    var nameInput = document.getElementById("new-group-name");
    nameInput.focus();
    function close() {
      document.removeEventListener("keydown", onKey);
      if (appRoot) appRoot.inert = previousInert;
      document.body.style.overflow = previousOverflow;
      ov.remove();
      if (returnFocus && returnFocus.focus) returnFocus.focus();
    }
    function onKey(e) { if (e.key === "Escape") close(); }
    document.addEventListener("keydown", onKey);
    ov.addEventListener("click", function(e) { if (e.target === ov) close(); });
    document.getElementById("create-group-cancel").addEventListener("click", close);
    document.getElementById("create-group-form").addEventListener("submit", function(e) {
      e.preventDefault();
      var save = document.getElementById("create-group-save");
      var error = document.getElementById("create-group-error");
      save.disabled = true;
      error.textContent = "";
      fetch("/api/db/groups", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({name: nameInput.value.trim(), description: document.getElementById("new-group-description").value.trim()})
      }).then(function(r) { return r.json().then(function(j) { if (!r.ok) throw new Error(j.error || "Could not create group"); return j; }); })
        .then(function() {
          clearFetchCachePrefix("/api/db/groups");
          toast("Group created.");
          close();
          renderPrivate();
        }).catch(function(err) {
          error.textContent = err.message;
          save.disabled = false;
          nameInput.focus();
        });
    });
  }

  // REG_LABELS kept as empty: all 23 authorized groups in private_groups are
  // valid targets for "+ Add Member". The backend validates against the
  // database, so no hardcoded exclusion list is needed on the frontend.
  var REG_LABELS = {};

  function na(v) { return (v === null || v === undefined || v === "") ? "Not available" : esc(v); }

  function closeAddMemberModal() {
    var ov = document.getElementById("add-member-overlay");
    if (!ov) return;
    if (ov._escHandler) document.removeEventListener("keydown", ov._escHandler);
    document.body.style.overflow = ov._prevBodyOverflow || "";
    document.documentElement.style.overflow = ov._prevHtmlOverflow || "";
    ov.remove();
  }

  function clearFetchCachePrefix(prefix) {
    if (prefix === "/api/db/") {
      profileCache = {};
      searchCache = {};
      ++profToken;
    }
    Object.keys(_fetchCache).forEach(function (k) { if (k.indexOf(prefix) === 0) delete _fetchCache[k]; });
  }

  function openAddMemberModal(groupName) {
    closeAddMemberModal();
    var ov = document.createElement("div");
    ov.id = "add-member-overlay";
    ov.className = "modal-wrap";
    ov.innerHTML =
      '<div class="modal" role="dialog" aria-label="Add member">' +
      '<div class="modal-head"><h3>Add Member to ' + esc(groupName) + '</h3>' +
      '<p class="m-sub">Search existing shareholders currently classified as Public, then click a result to add it to the selected list on the right. ' +
      'Confirming reassigns their Demat holding to this Public Group — it is a classification change, not a purchase.</p></div>' +
      '<div class="modal-form"><div class="modal-body">' +
      '<div class="am-layout">' +
      '<div class="am-main">' +
      '<div class="field"><label for="am-search">Search Public shareholders</label>' +
      '<input id="am-search" type="search" placeholder="Name, PAN, DP ID or demat account…" autocomplete="off"></div>' +
      '<div id="am-error"></div>' +
      '<div id="am-results"><div class="empty"><b>Search Public shareholders</b>Type at least 2 characters (name, PAN, DP ID or demat account).</div></div>' +
      '</div>' +
      '<aside class="am-panel" id="am-panel" aria-label="Selected members">' +
      '<div class="am-panel-head"><h4>Selected members</h4>' +
      '<div class="am-panel-dest">Destination Public Group: <b title="' + esc(groupName) + '">' + esc(groupName) + '</b></div></div>' +
      '<div class="am-panel-list" id="am-panel-list"></div>' +
      '<div class="am-panel-foot" id="am-panel-foot"></div>' +
      '</aside>' +
      '</div>' +
      '</div>' +
      '<div class="modal-actions">' +
      '<div class="field am-admin-field"><label for="am-admin">Recorded by</label><input id="am-admin" type="text" value="' + esc(displayName) + '" readonly></div>' +
      '<div class="am-actions-right"><button class="btn small" id="am-cancel" type="button">Cancel</button> ' +
      '<button class="btn small primary" id="am-do-all" type="button" disabled>Confirm assignments</button></div>' +
      '</div>' +
      "</div></div>";
    document.body.appendChild(ov);
    // Lock background scrolling (restored in closeAddMemberModal); Escape closes.
    ov._prevBodyOverflow = document.body.style.overflow;
    ov._prevHtmlOverflow = document.documentElement.style.overflow;
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    ov._escHandler = function (e) { if (e.key === "Escape") closeAddMemberModal(); };
    document.addEventListener("keydown", ov._escHandler);

    var selectedList = []; // search-result objects, in selection order; never replaced by later searches
    var debounceT = null;
    var searchSeq = 0;
    function normPan(p) { return p ? String(p).replace(/[^A-Za-z0-9]/g, "").toUpperCase() : ""; }
    function findSelected(r) {
      for (var i = 0; i < selectedList.length; i++) {
        if (selectedList[i].key === r.key) return i;
        var pa = normPan(selectedList[i].pan), pb = normPan(r.pan);
        if (pa && pb && pa === pb) return i;
      }
      return -1;
    }
    function showError(msg) {
      var el = document.getElementById("am-error");
      if (el) el.innerHTML = msg ? '<div class="note-box">' + esc(msg) + "</div>" : "";
    }
    function renderPanel() {
      var list = document.getElementById("am-panel-list");
      var foot = document.getElementById("am-panel-foot");
      var btn = document.getElementById("am-do-all");
      if (!list || !foot) return;
      var total = 0;
      if (!selectedList.length) {
        list.innerHTML = '<div class="empty"><b>No shareholders selected yet</b>Search on the left and click a result to add it here.</div>';
      } else {
        list.innerHTML = selectedList.map(function (r) {
          total += Number(r.publicShares) || 0;
          var existing = r.existingGroups || [];
          var warn = "";
          if ((existing.length && existing.indexOf(groupName) < 0) || r._needsOverride) {
            warn = '<div class="am-entry-warn">Already in: <b>' + esc(existing.join(", ") || "another Public Group") +
              '</b></div><label class="am-override-label"><input type="checkbox" class="am-override" data-am-key="' + esc(r.key) + '"> Confirm this additional assignment</label>';
          } else if (existing.indexOf(groupName) >= 0) {
            warn = '<div class="am-entry-warn">Already a member of <b>' + esc(groupName) + '</b> — shares will merge, quantity unchanged.</div>';
          }
          return '<div class="am-entry" data-am-entry="' + esc(r.key) + '">' +
            '<div class="am-entry-top"><span class="am-entry-name" title="' + esc(r.name) + '">' + esc(r.name) + '</span>' +
            '<button class="btn small am-remove" type="button" data-remove-key="' + esc(r.key) + '" aria-label="Remove ' + esc(r.name) + '" title="Remove">×</button></div>' +
            '<dl class="am-entry-meta">' +
            "<div><dt>PAN</dt><dd class=\"mono\" title=\"" + esc(na(r.pan)) + "\">" + na(r.pan) + "</dd></div>" +
            "<div><dt>Demat shares</dt><dd title=\"" + fmt(r.publicShares) + "\">" + fmt(r.publicShares) + "</dd></div></dl>" +
            warn + "</div>";
        }).join("");
      }
      foot.innerHTML =
        "<div><span>Selected</span><b>" + selectedList.length + "</b></div>" +
        "<div><span>Total Demat shares to reassign</span><b title=\"" + fmt(total) + "\">" + fmt(total) + "</b></div>" +
        '<div class="am-panel-dest">to <b title="' + esc(groupName) + '">' + esc(groupName) + "</b></div>";
      if (btn) {
        btn.disabled = !selectedList.length;
        btn.textContent = selectedList.length
          ? "Confirm " + selectedList.length + " assignment" + (selectedList.length > 1 ? "s" : "") + " to " + groupName
          : "Confirm assignments";
      }
      // Re-mark any currently visible search rows that are selected.
      document.querySelectorAll("#am-results tr[data-am-idx]").forEach(function (tr) {
        var idx = parseInt(tr.getAttribute("data-am-idx"), 10);
        var r = (ov._lastResults || [])[idx];
        if (r && findSelected(r) >= 0) tr.classList.add("selected");
      });
    }
    function addSelected(r) {
      if (findSelected(r) >= 0) return; // duplicates are ignored, never replace
      selectedList.push(r);
      renderPanel();
    }
    function removeSelected(key) {
      selectedList = selectedList.filter(function (r) { return r.key !== key; });
      document.querySelectorAll("#am-results tr[data-am-idx]").forEach(function (tr) {
        var idx = parseInt(tr.getAttribute("data-am-idx"), 10);
        var r = (ov._lastResults || [])[idx];
        if (r && findSelected(r) < 0) tr.classList.remove("selected");
      });
      renderPanel();
    }
    function overrideChecked(r) {
      var cb = document.querySelector('#am-panel-list .am-override[data-am-key="' + r.key.replace(/"/g, "") + '"]');
      return cb ? cb.checked : false;
    }
    function renderResults(results) {
      ov._lastResults = results;
      var box = document.getElementById("am-results");
      if (!box) return;
      if (!results.length) {
        box.innerHTML = '<div class="empty"><b>No matching Public shareholders</b>Try a different name, PAN, DP ID or demat account.</div>';
        return;
      }
      var rows = results.map(function (r, i) {
        var loc = na(r.city) + ", " + na(r.state);
        var title = esc(r.name) + " \nClassification: " + esc(r.classification) +
          "\nLocation: " + esc(loc) + "\nPAN: " + esc(na(r.pan)) +
          "\nDemat shares: " + fmt(r.publicShares) + "\nDP ID: " + esc(na(r.dpId)) +
          "\nFolio: " + esc(na(r.folio)) +
          (findSelected(r) >= 0 ? "\nAlready selected" : "\nClick to add to selected members");
        var cls = findSelected(r) >= 0 ? ' class="selected"' : "";
        return "<tr data-am-idx=\"" + i + "\"" + cls + " style=\"cursor:pointer\" title=\"" + title + "\"><td class=\"row-title\" title=\"" + esc(r.name) + "\">" + esc(r.name) + "</td><td>" +
          esc(r.classification) + "</td><td title=\"" + esc(loc) + "\">" + loc + "</td><td class=\"mono\" title=\"" + esc(na(r.pan)) + "\">" + na(r.pan) + "</td><td>" +
          fmt(r.publicShares) + "</td><td class=\"mono\" title=\"" + esc(na(r.dpId)) + "\">" + na(r.dpId) + "</td><td class=\"mono\" title=\"" + esc(na(r.folio)) + "\">" + na(r.folio) + "</td></tr>";
      }).join("");
      box.innerHTML = '<div class="table-wrap"><table><thead><tr><th>Shareholder</th><th>Classification</th>' +
        "<th>Location</th><th>PAN</th><th>Demat shares</th><th>DP ID / Demat account</th><th>Folio</th></tr></thead><tbody>" + rows + "</tbody></table></div>";
      box.querySelectorAll("tr[data-am-idx]").forEach(function (tr) {
        tr.addEventListener("click", function () {
          var r = results[parseInt(tr.getAttribute("data-am-idx"), 10)];
          tr.classList.add("selected");
          addSelected(r);
        });
      });
    }
    function postAdd(r, admin, override) {
      return fetch("/api/db/add-member", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: r.key, group: groupName, administrator: admin, confirmOverride: override })
      }).then(function (resp) {
        return resp.json().catch(function () { return {}; }).then(function (j) { return { status: resp.status, j: j, r: r }; });
      });
    }
    function doConfirmAll() {
      if (!selectedList.length) return;
      var adminEl = document.getElementById("am-admin");
      var admin = adminEl ? adminEl.value.trim() : "";
      var pending = selectedList.slice();
      for (var i = 0; i < pending.length; i++) {
        var ex = pending[i].existingGroups || [];
        if (ex.length && ex.indexOf(groupName) < 0 && !overrideChecked(pending[i])) {
          showError("Tick the confirmation box for " + pending[i].name + " (already in " + ex.join(", ") + ") before confirming all assignments.");
          return;
        }
      }
      var btn = document.getElementById("am-do-all");
      if (btn) btn.disabled = true;
      showError("");
      var done = [], failed = [];
      var chain = Promise.resolve();
      pending.forEach(function (r) {
        chain = chain.then(function () {
          return postAdd(r, admin, overrideChecked(r)).then(function (res) {
            if (res.status === 200 && res.j.ok) {
              done.push({ r: r, moved: Number(res.j.sharesMoved) || 0 });
            } else {
              if (res.status === 409 && res.j.requiresConfirmation) r._needsOverride = true;
              failed.push({ r: r, msg: res.j.error || ("HTTP " + res.status) });
            }
          }).catch(function (e) {
            failed.push({ r: r, msg: String((e && e.message) || e) });
          });
        });
      });
      chain.then(function () {
        if (!failed.length) {
          var movedTotal = done.reduce(function (s, d) { return s + d.moved; }, 0);
          closeAddMemberModal();
          clearFetchCachePrefix("/api/db/");
          toast("Added " + done.length + " shareholder" + (done.length > 1 ? "s" : "") + " to " + groupName + " — " + fmt(movedTotal) + " shares moved from Public (classification change only)");
          fetchJson("/api/db/overview").then(function (j) {
            D = j;
            return fetchJson("/api/db/groups");
          }).then(function (gr) {
            D.groups = gr.groups;
            renderGroup(groupName);
          }).catch(function () { renderGroup(groupName); });
        } else {
          if (done.length) {
            clearFetchCachePrefix("/api/db/");
            Promise.all([fetchJson("/api/db/overview"),fetchJson("/api/db/groups")]).then(([fresh,gr])=>{
              D=fresh;
              D.groups=gr.groups.map(withReportedBalance);
              if(document.getElementById("group-members-body")) renderGroup(groupName);
            }).catch(()=>toast("Refresh to see updated totals.",true));
          }
          // Keep only the failed selections in the panel; succeeded ones are already assigned.
          var failedKeys = {};
          failed.forEach(function (f) { failedKeys[f.r.key] = true; });
          selectedList = selectedList.filter(function (r) { return failedKeys[r.key]; });
          renderPanel();
          showError(done.length + " assignment(s) completed. Still to resolve: " +
            failed.map(function (f) { return f.r.name + " (" + f.msg + ")"; }).join("; "));
          var b = document.getElementById("am-do-all");
          if (b) b.disabled = !selectedList.length;
        }
      });
    }
    var searchEl = document.getElementById("am-search");
    searchEl.addEventListener("input", function () {
      clearTimeout(debounceT);
      var q = searchEl.value.trim();
      var box = document.getElementById("am-results");
      // NOTE: selectedList and the right panel are intentionally untouched here.
      if (q.length < 2) {
        searchSeq++;
        box.innerHTML = '<div class="empty"><b>Search Public shareholders</b>Type at least 2 characters (name, PAN, DP ID or demat account).</div>';
        return;
      }
      // Show loading immediately (previous results must not pass as current),
      // then debounce the request by 140ms; stale responses are ignored.
      box.innerHTML = messageLoadingHTML();
      var mySeq = ++searchSeq;
      debounceT = setTimeout(function () {
        if (mySeq !== searchSeq) return;
        fetchJson("/api/db/add-member-search?q=" + encodeURIComponent(q) + "&group=" + encodeURIComponent(groupName))
          .then(function (j) { if (mySeq === searchSeq) renderResults(j.results || []); })
          .catch(function (e) {
            if (mySeq !== searchSeq) return;
            box.innerHTML = '<div class="empty"><b>Search failed</b>' + esc(String((e && e.message) || e)) + " — clear and retype to retry.</div>";
          });
      }, 140);
    });
    document.getElementById("am-panel-list").addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-remove-key]") : null;
      if (b) removeSelected(b.getAttribute("data-remove-key"));
    });
    document.getElementById("am-do-all").addEventListener("click", doConfirmAll);
    document.getElementById("am-cancel").addEventListener("click", closeAddMemberModal);
    ov.addEventListener("click", function (e) { if (e.target === ov) closeAddMemberModal(); });
    renderPanel();
    searchEl.focus();
  }

  function renderGroup(name) {
    var g = null;
    (D.groups || []).forEach(function (x) { if (x.name === name) g = x; });
    if (!g) return renderPrivate();
    setHead(g.name, "Public Groups");
    if (!document.getElementById("group-members-body")) view.innerHTML = messageLoadingHTML();
    fetchJson("/api/db/group?name=" + encodeURIComponent(name)).then(function (det) {
      var members = det.members;
    var pinKey = "ampl:pinned-members:" + name;
    var pinnedKeys = members.filter(function(m){return m.pinned;}).map(function(m){return m.key;});
    members.sort(function(a,b){return Number(b.pinned)-Number(a.pinned);});
    const memberComparison = Boolean(det.previousDate && det.previousDate !== det.reportingDate);
    if (!memberComparison) g = withReportedBalance(g);
    if (det.comparisonSource === "account") {
      g = Object.assign({}, g, {previous:g.matchedPrevious, prevPct:null});
    }
    const previousDate = memberComparison ? det.previousDate : g.reportedDate;
    const hasGroupComparison = Boolean(previousDate && g.previous != null);
    var chg = det.comparisonSource === "account" ? g.memberHoldingChange : (hasGroupComparison && g.previous !== null ? g.current - g.previous : null);
    var kpis = [
      ["Previous Holding", hasGroupComparison ? fmt(g.previous) : "—", hasGroupComparison ? previousDate : "No prior balance", "slate"],
      ["Current Holding", fmt(g.current), D.meta.reportingDate, ""],
      ["Net Change", chg != null ? fmtSigned(chg) : "—", chg != null ? "Member holding changes" : "No complete member comparison", chg >= 0 ? "" : "red"],
      ["Ownership", fmtPct(g.currPct), hasGroupComparison ? "Previous " + fmtPct(g.prevPct) : "No prior comparison", "peach"],
      ["Members", fmt(members.length), "In this list", ""]
    ];
    var kpiHtml = kpis.map(function (k) {
      return '<div class="kpi ' + k[3] + '"><div class="k-label">' + esc(k[0]) + '</div><div class="k-value">' +
        esc(k[1]) + '</div><div class="k-note">' + esc(k[2]) + "</div></div>";
    }).join("");

    var rows = members.map(function (m) {
      var diffPct = (memberComparison && m.currPct !== null && m.prevPct !== null) ? m.currPct - m.prevPct : null;
      var pinned = pinnedKeys.indexOf(m.key) >= 0;
      return '<tr data-member-key="' + esc(m.key) + '" data-member-name="' + esc(m.name) + '"><td class="row-title">' +
        (pinned ? '<span class="member-pin-indicator" title="Pinned member" aria-label="Pinned">●</span>' : '') + esc(m.name) + "</td><td>" + fmt(m.previous) +
        "</td><td>" + fmt(m.current) + "</td><td>" + fmtSigned(m.change) +
        "</td><td>" + fmtPct(m.prevPct) + "</td><td>" + fmtPct(m.currPct) + "</td><td>" +
        signedPct(diffPct) + "</td><td>" + statusBadge(m.membership) + "</td><td>" +
        statusBadge(m.identity) + "</td><td class=\"mono\">" + esc(m.pan || "-") + "</td></tr>";
    }).join("");

    view.innerHTML =
      '<div class="view-head"><div><h2>' + esc(g.name) + '</h2><p>' + (hasGroupComparison ? 'Group comparison · ' + esc(previousDate) + " → " + esc(det.reportingDate) : 'Current holdings · no comparable prior group balance') + '</p></div>' +
      '<div class="spacer">' + (!REG_LABELS[g.name] ? '<button class="btn small primary" id="add-member-btn" type="button">+ Add Member</button> ' : '') + '<button class="btn small" id="group-back" type="button">← Public Groups</button></div></div>' +
      '<div class="grid-kpis group-kpis">' + kpiHtml + "</div>" +
      '<div class="card"><h3>Members</h3><div class="card-sub">' + members.length + " member records · " + (memberComparison ? "Account matches shown where available · unmatched records remain blank" : hasGroupComparison ? "Prior report has group totals only. Individual balances are unverified." : "current snapshot only") + "</div>" +
      '<div class="table-wrap"><table><thead><tr><th>Member</th><th>Previous</th><th>Current</th><th>Change</th><th>Previous %</th><th>Current %</th><th>Change %</th><th>Membership</th><th>Identity</th><th>PAN</th></tr></thead><tbody id="group-members-body">' +
      rows + "</tbody></table></div></div>";

    document.getElementById("group-members-body").addEventListener("contextmenu", function(e) {
      var tr = e.target.closest ? e.target.closest("tr[data-member-key]") : null;
      if (!tr) return;
      e.preventDefault();
      openMemberContextMenu(e.clientX, e.clientY, name, tr.getAttribute("data-member-key"), tr.getAttribute("data-member-name"), pinKey);
    });
    var backBtn = document.getElementById("group-back");
    if (backBtn) backBtn.addEventListener("click", function () { renderPrivate(); });
    var addBtn = document.getElementById("add-member-btn");
    if (addBtn) addBtn.addEventListener("click", function () { openAddMemberModal(g.name); });
    }).catch(function (e) { dbErrorView(e.message); });
  }

  function confirmMemberRemoval(member, group) {
    return new Promise(function(resolve) {
      const dialog=document.createElement("dialog");
      dialog.className="group-confirm removal-confirm";
      dialog.innerHTML=`<div class="removal-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/></svg></div>
        <h3>Remove member?</h3><p>Move <strong>${esc(member)}</strong> from <strong>${esc(group)}</strong> to Public.</p>
        <div class="removal-note">Only the latest classification changes. Earlier reports and share totals stay unchanged.</div>
        <div class="modal-actions"><button class="btn small" data-cancel>Cancel</button>
        <button class="btn small primary delete" data-remove>Remove member</button></div>`;
      document.body.append(dialog);
      let confirmed=false;
      dialog.querySelector("[data-cancel]").onclick=()=>dialog.close();
      dialog.querySelector("[data-remove]").onclick=()=>{confirmed=true;dialog.close();};
      dialog.onclose=()=>{dialog.remove();resolve(confirmed);};
      dialog.showModal();
      dialog.querySelector("[data-cancel]").focus();
    });
  }

  function openMemberContextMenu(x, y, groupName, key, memberName, pinKey) {
    closeMemberContextMenu();
    var pinned = Array.from(document.querySelectorAll(".member-pin-indicator")).length ? [] : [];
    var row=Array.from(document.querySelectorAll("#group-members-body tr")).find(function(r){return r.dataset.memberKey===key;});
    var isPinned=!!row?.querySelector(".member-pin-indicator");
    var menu = document.createElement("div");
    menu.id = "member-context-menu";
    menu.className = "member-context-menu";
    menu.setAttribute("role", "menu");
    menu.innerHTML = '<div class="member-context-head"><span>MEMBER ACTIONS</span><strong>' + esc(memberName) + '</strong></div>' +
      '<div class="member-context-actions">' +
      '<button type="button" role="menuitem" data-action="pin"><span class="member-action-icon pin-action-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 4 5 5-4 1-4 4 1 5-2 2-1-6-6-1 2-2 5 1 4-4z"/></svg></span><span class="member-action-copy"><strong>' + (isPinned ? 'Unpin member' : 'Pin member') + '</strong><small>' + (isPinned ? 'Remove from the top of this list' : 'Keep at the top of this list') + '</small></span></button>' +
      '<button type="button" role="menuitem" class="remove-member-action" data-action="remove"><span class="member-action-icon remove-action-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/></svg></span><span class="member-action-copy"><strong>Remove from group</strong><small>Return latest holding to Public</small></span></button>' +
      '</div>';
    document.body.appendChild(menu);
    var rect = menu.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(x, window.innerWidth - rect.width - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(y, window.innerHeight - rect.height - 8)) + "px";
    function cleanup() {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", onKey);
      menu.remove();
    }
    menu._cleanup = cleanup;
    function outside(e) { if (!menu.contains(e.target)) cleanup(); }
    function onKey(e) { if (e.key === "Escape") cleanup(); }
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", onKey);
    menu.addEventListener("click", function(e) {
      var button = e.target.closest ? e.target.closest("button[data-action]") : null;
      if (!button) return;
      var action = button.getAttribute("data-action");
      if (action === "pin") {
        cleanup();
        fetch("/api/db/pin-member",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({key:key,group:groupName,pinned:!isPinned})})
          .then(async function(r){if(!r.ok)throw new Error("Could not save pin.");})
          .then(function(){clearFetchCachePrefix("/api/db/group?");renderGroup(groupName);})
          .catch(function(e){toast(e.message,true);});
        return;
      }
      cleanup();
      confirmMemberRemoval(memberName, groupName).then(function(confirmed) {
      if (!confirmed) return;
      fetch("/api/db/remove-member", {
        method: "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({key: key, group: groupName})
      }).then(function(r) { return r.json().then(function(j) { if (!r.ok) throw new Error(j.error || "Could not remove member"); return j; }); })
        .then(function() {
          clearFetchCachePrefix("/api/db/");
          var scrollY=window.scrollY;
          var row=Array.from(document.querySelectorAll("#group-members-body tr")).find(function(r){return r.dataset.memberKey===key;});
          if (row) row.remove();
          toast("Member removed from " + groupName + ".");
          Promise.all([fetchJson("/api/db/groups"),fetchJson("/api/db/overview")])
            .then(function(results){
              D=results[1];
              D.groups=results[0].groups.map(withReportedBalance);
              var current=document.getElementById("group-members-body");
              if (!current) return;
              renderGroup(groupName);
              requestAnimationFrame(function(){window.scrollTo(0,scrollY);});
            }).catch(function(){toast("Member removed. Refresh to update totals.",true);});
        }).catch(function(err) { toast(err.message, true); });
      });
    });
    menu.querySelector("button").focus();
  }

  function closeMemberContextMenu() {
    var menu = document.getElementById("member-context-menu");
    if (menu && menu._cleanup) menu._cleanup();
    else if (menu) menu.remove();
  }

  /* ---------------- Navigation / search / mobile ---------------- */
  /* ---------------- Navigation / routing ----------------
     Single source of truth: the URL hash. Root (no hash) = Overview.
     Sidebar clicks write the hash; hashchange (Back/Forward/refresh)
     renders from it. Programmatic renders suppress the echo event. */
  var ROUTES = { overview: "#overview", private: "#private", intelligence: "#intelligence", region: "#region" };
  var currentRoute = null, suppressHash = false;

  function setHash(h) {
    suppressHash = true;
    try { location.hash = h; } catch (e) {}
    setTimeout(function () { suppressHash = false; }, 350);
  }
  function markActive(page) {
    document.querySelectorAll("#nav a").forEach(function (a) {
      if (a.classList.toggle("active", a.dataset.page === page)) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }
  function show(page) {
    ++profToken;
    if (!D) { dbErrorView("Still connecting to Neon…"); return; }
    if (page === "intelligence") renderIntelligence("", null);
    else if (page === "region") renderRegion();
    else if (page === "private") renderPrivate();
    else renderOverview();
  }
  function activate(page) {
    currentRoute = ROUTES[page];
    setHash(ROUTES[page]);
    markActive(page);
    show(page);
    window.scrollTo({top:0,behavior:"instant"});
  }
  function routeFromHash() {
    var h = location.hash || "";
    if (h.indexOf("#shareholder/") === 0) {
      if (h === currentRoute) return;
      currentRoute = h;
      markActive("intelligence");
      var k = decodeURIComponent(h.slice("#shareholder/".length));
      openProfile(k, "");
      return;
    }
    var map = { "": "overview", "#overview": "overview", "#private": "private",
                "#intelligence": "intelligence", "#region": "region" };
    var page = map[h] || "overview";
    if (ROUTES[page] === currentRoute) return;
    currentRoute = ROUTES[page];
    markActive(page);
    show(page);
  }
  window.addEventListener("hashchange", function () {
    if (suppressHash) { suppressHash = false; return; }
    routeFromHash();
  });
  document.querySelectorAll("#nav a").forEach(function (a) {
    a.addEventListener("click", function (e) { e.preventDefault(); activate(a.getAttribute("data-page")); });
  });
  /* (Topbar search removed: shareholder search now lives in the
     Shareholder Intelligence module.) */

  /* ---------------- Needs Attention ---------------- */
  var ATTN_LABELS = {
    "fuzzy_candidate": ["Possible identity match", "b-warn"],
    "multi_category_identity": ["Conflicting classifications", "b-plum"],
    "private_member_missing": ["Missing shareholder record", "b-bad"],
    "shared_pan_multiple_names": ["PAN used by multiple names", "b-warn"],
    "prospect_unconfirmed": ["Prospect awaiting verification", "b-warn"],
    "prospect_possible_match": ["Prospect possible match", "b-warn"],
    "upload_validation_failed": ["Import validation error", "b-bad"]
  };
  /* ---------------- Shareholder Intelligence (Neon-backed) ---------------- */
  function normName(s) {
    return String(s || "").toUpperCase().replace(/[^A-Z0-9 ]/g, " ").replace(/\s+/g, " ").trim();
  }
  function snapshotLabel(e) {
    if (e && e.label) return e.label;
    return typeof e === "string" ? e : "-";
  }

  function holdingTimeline(rows) {
    const values = rows.filter(r => r.present).map(r => r.shares);
    const low = Math.min(...values), high = Math.max(...values);
    const x = i => 100 * (i + .5) / rows.length;
    const y = r => !r.present || high === low ? 50 : 76 - 52 * (r.shares - low) / (high - low);
    const lines = rows.map((r,i) => {
      const prev = rows[i-1];
      if (!prev?.present || !r.present) return "";
      return `<line x1="${x(i-1)}%" x2="${x(i)}%" y1="${y(prev)}%" y2="${y(r)}%"
        stroke="#00887e" stroke-width="2" ${prev.nameOnly || r.nameOnly ? 'stroke-dasharray="5 5"' : ''}/>`;
    }).join("");
    const points = rows.map((r,i) => `
      <div class="holding-stop ${!r.present ? 'missing' : r.nameOnly ? 'tentative' : ''}" style="--level:${y(r)}%">
        <strong>${r.present ? fmt(r.shares) : '&mdash;'}</strong><i></i>
        <span>${esc(snapshotLabel(r).replaceAll('-', ' '))}</span>
        <small>${!r.present ? (r.nameOnly ? 'No unique match' : 'No record') : r.nameOnly ? 'Name only' : 'Register'}</small>
      </div>`).join("");
    return `<div class="holding-scroll"><div class="holding-track" style="min-width:${rows.length*130}px">
      <svg aria-hidden="true">${lines}</svg>${points}</div></div>`;
  }

  function trajectorySvg(sh) {
    // Build separate Physical, Demat, and Total point series from snapshots.
    // Each snapshot entry has physical_shares and demat_shares from the backend.
    // Missing record (present=false) = gap, not zero — no invented dates.
    var pts_phys = [], pts_demat = [], pts_total = [], timeline = [];
    // Track last value per mode for % change from previous snapshot
    var lastPhys = null, lastDemat = null, lastTotal = null;

    if (sh.snapshots && sh.snapshots.length) {
      sh.snapshots.forEach(function (e) {
        var label = snapshotLabel(e);
        timeline.push(label);
        if (!e.present) { lastTotal=null; return; }
        var phys = (e.physical_shares !== null && e.physical_shares !== undefined) ? e.physical_shares : 0;
        var demat = (e.demat_shares !== null && e.demat_shares !== undefined) ? e.demat_shares : 0;
        var tot = e.nameOnly ? e.shares : phys + demat;

        if (phys > 0) {
          var pct = lastPhys !== null ? Math.round((phys - lastPhys) / lastPhys * 10000) / 100 : null;
          pts_phys.push({ label: label, shares: phys, pct: pct });
          lastPhys = phys;
        }
        if (demat > 0) {
          var pctD = lastDemat !== null ? Math.round((demat - lastDemat) / lastDemat * 10000) / 100 : null;
          pts_demat.push({ label: label, shares: demat, pct: pctD });
          lastDemat = demat;
        }
        if (tot > 0 || e.nameOnly) {
          var pctT = lastTotal > 0 ? Math.round((tot - lastTotal) / lastTotal * 10000) / 100 : null;
          pts_total.push({ label: label, shares: tot, pct: pctT });
          lastTotal = tot;
        }
      });
    }
    // If no per-mode snapshot data, fall back to old weeklySeries behaviour
    if (!pts_phys.length && !pts_demat.length && !pts_total.length) {
      if (sh.weeklySeries && sh.weeklySeries.length) {
        pts_phys = sh.weeklySeries.map(function (p) { return { label: p.date, shares: p.shares, pct: null }; });
        timeline = pts_phys.map(function(p){return p.label;});
      } else if (sh.snapshots && sh.snapshots.length) {
        pts_phys = sh.snapshots.map(function (e) {
          return e.present ? { label: snapshotLabel(e), shares: e.shares, pct: null } : null;
        });
        timeline = sh.snapshots.map(snapshotLabel);
      }
    }
    var all_vals = [];
    if (pts_phys.length) all_vals = all_vals.concat(pts_phys.map(function (p) { return p.shares; }));
    if (pts_demat.length) all_vals = all_vals.concat(pts_demat.map(function (p) { return p.shares; }));
    if (pts_total.length) all_vals = all_vals.concat(pts_total.map(function (p) { return p.shares; }));
    if (!all_vals.length) return '<div class="chart-empty">No recorded holdings</div>';
    // Determine chart dimensions
    var chartW = 1000, chartH = 260;
    // Compute independent Y ranges for each series
    var phys_min = Infinity, phys_max = -Infinity;
    if (pts_phys.length) {
      phys_min = Math.min.apply(null, pts_phys.map(function (p) { return p.shares; }));
      phys_max = Math.max.apply(null, pts_phys.map(function (p) { return p.shares; }));
    }
    var demat_min = Infinity, demat_max = -Infinity;
    if (pts_demat.length) {
      demat_min = Math.min.apply(null, pts_demat.map(function (p) { return p.shares; }));
      demat_max = Math.max.apply(null, pts_demat.map(function (p) { return p.shares; }));
    }
    var total_min = Infinity, total_max = -Infinity;
    if (pts_total.length) {
      total_min = Math.min.apply(null, pts_total.map(function (p) { return p.shares; }));
      total_max = Math.max.apply(null, pts_total.map(function (p) { return p.shares; }));
    }
    // If only one mode has data, use that range for the others
    if (pts_phys.length && !pts_demat.length) { demat_min = phys_min; demat_max = phys_max; }
    else if (!pts_phys.length && pts_demat.length) { phys_min = demat_min; phys_max = demat_max; }
    if (!pts_total.length && (pts_phys.length || pts_demat.length)) {
      total_min = Math.min(phys_min === Infinity ? Infinity : phys_min, demat_min === Infinity ? Infinity : demat_min);
      total_max = Math.max(phys_max === -Infinity ? -Infinity : phys_max, demat_max === -Infinity ? -Infinity : demat_max);
    }
    // If ranges are identical, add slight padding
    if (phys_min === phys_max) { phys_min -= 1; phys_max += 1; }
    if (demat_min === demat_max) { demat_min -= 1; demat_max += 1; }
    if (total_min === total_max) { total_min -= 1; total_max += 1; }

    var T = 24, B = 48, L = 66, R = 42;
    var maxShares = Math.max.apply(null, all_vals);
    var rawStep = maxShares / 4 || 1;
    var magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
    var yStep = Math.max(1, Math.ceil(rawStep / magnitude) * magnitude);
    var yMax = Math.max(yStep, Math.ceil(maxShares / yStep) * yStep);
    if (maxShares === yMax) yMax += yStep;
    function xAt(label) {
      var idx = timeline.indexOf(label);
      var span = chartW - L - R;
      if (timeline.length < 2) return L + span;
      var first = Date.parse(timeline[0]), last = Date.parse(timeline[timeline.length - 1]), point = Date.parse(label);
      return Number.isFinite(point) && last > first ? L + (point-first)*span/(last-first) :
        L + Math.max(0, idx) * span / (timeline.length - 1);
    }
    function X_phys(p) { return xAt(p.label); }
    function X_demat(p) { return xAt(p.label); }
    function X_total(p) { return xAt(p.label); }
    function Y(v) { return T + (yMax - v) * (chartH - T - B) / yMax; }
    function Y_phys(v) { return Y(v); }
    function Y_demat(v) { return Y(v); }
    function Y_total(v) { return Y(v); }

    var axesHtml = "";
    for (var tick = 0; tick <= yMax; tick += yStep) {
      var ty = Y(tick).toFixed(1);
      axesHtml += '<line class="chart-grid-line" x1="' + L + '" y1="' + ty + '" x2="' + (chartW-R) + '" y2="' + ty + '"/>' +
        '<text class="chart-axis-tick chart-y-tick" x="' + (L-10) + '" y="' + (Number(ty)+3.5) + '" text-anchor="end">' + esc(fmt(tick)) + '</text>';
    }
    axesHtml += '<line class="chart-axis-line" x1="' + L + '" y1="' + T + '" x2="' + L + '" y2="' + (chartH-B) + '"/>' +
      '<line class="chart-axis-line" x1="' + L + '" y1="' + (chartH-B) + '" x2="' + (chartW-R) + '" y2="' + (chartH-B) + '"/>' +
      '<text class="chart-axis-title" x="17" y="' + (chartH/2) + '" transform="rotate(-90 17 ' + (chartH/2) + ')" text-anchor="middle">Shares</text>' +
      '<text class="chart-axis-title" x="' + ((L+chartW-R)/2) + '" y="' + (chartH-10) + '" text-anchor="middle">Reporting date</text>';
    var xIndices = [];
    if (timeline.length <= 6) { for (var xi=0; xi<timeline.length; xi++) xIndices.push(xi); }
    else { for (var xt=0; xt<6; xt++) xIndices.push(Math.round(xt*(timeline.length-1)/5)); }
    xIndices.forEach(function(idx) {
      var tx = xAt(timeline[idx]).toFixed(1);
      axesHtml += '<line class="chart-x-tick" x1="' + tx + '" y1="' + (chartH-B) + '" x2="' + tx + '" y2="' + (chartH-B+4) + '"/>' +
        '<text class="chart-axis-tick chart-x-tick-label" x="' + tx + '" y="' + (chartH-B+17) + '" text-anchor="middle">' + esc(timeline[idx]) + '</text>';
    });
    var singleSnapshotGuide = "";
    if (timeline.length === 1) {
      var guideY = Y(maxShares).toFixed(1);
      singleSnapshotGuide = '<line class="chart-single-guide" x1="' + L + '" y1="' + guideY + '" x2="' + (chartW-R) + '" y2="' + guideY + '"/>' +
        '<line class="chart-single-guide chart-single-guide-vertical" x1="' + (chartW-R) + '" y1="' + T + '" x2="' + (chartW-R) + '" y2="' + (chartH-B) + '"/>';
    }

    // Tooltip helper: date + shares + mode + % change from previous snapshot
    function tip(p, mode) {
      var chg = p.pct !== null ? " (" + (p.pct >= 0 ? "+" : "") + p.pct + "% vs prev)" : " (first record)";
      return esc(p.label) + ": " + fmt(p.shares) + " shares - " + mode + chg;
    }

    // Build path and hit areas for Physical series
    var d_phys = "", pen_phys = false, hits_phys = "", marks_phys = "";
    pts_phys.forEach(function (p) {
      if (!p) { pen_phys = false; return; }
      var x = X_phys(p).toFixed(1), y = Y_phys(p.shares).toFixed(1);
      d_phys += (pen_phys ? "L" : "M") + x + " " + y;
      pen_phys = true;
      hits_phys += '<circle cx="' + x + '" cy="' + y + '" r="5" fill="none" stroke="none" pointer-events="all">' +
        '<title>' + tip(p, "Physical") + '</title></circle>';
      marks_phys += '<circle class="chart-point" cx="' + x + '" cy="' + y + '" r="3.5" fill="#028B82"/>';
    });

    // Build path and hit areas for Demat series
    var d_demat = "", pen_demat = false, hits_demat = "", marks_demat = "";
    pts_demat.forEach(function (p) {
      if (!p) { pen_demat = false; return; }
      var x = X_demat(p).toFixed(1), y = Y_demat(p.shares).toFixed(1);
      d_demat += (pen_demat ? "L" : "M") + x + " " + y;
      pen_demat = true;
      hits_demat += '<circle cx="' + x + '" cy="' + y + '" r="5" fill="none" stroke="none" pointer-events="all">' +
        '<title>' + tip(p, "Demat") + '</title></circle>';
      marks_demat += '<circle class="chart-point" cx="' + x + '" cy="' + y + '" r="3.5" fill="#006969"/>';
    });

    // Build path and hit areas for Total series (physical + demat per snapshot)
    var lastTotalIndex=-1, d_total = "", pen_total = false, hits_total = "", marks_total = "";
    pts_total.forEach(function (p) {
      if (!p) { pen_total = false; return; }
      var x = X_total(p).toFixed(1), y = Y_total(p.shares).toFixed(1);
      d_total += (pen_total && timeline.indexOf(p.label)===lastTotalIndex+1 ? "L" : "M") + x + " " + y;
      lastTotalIndex=timeline.indexOf(p.label); pen_total = true;
      hits_total += '<circle cx="' + x + '" cy="' + y + '" r="5" fill="none" stroke="none" pointer-events="all">' +
        '<title>' + tip(p, "Total") + '</title></circle>';
      if (pts_total.length <= 12 || p === pts_total[0] || p === pts_total[pts_total.length-1])
        marks_total += '<circle class="chart-point" cx="' + x + '" cy="' + y + '" r="3" fill="#007d73"/>';
    });

    // Legend with toggle controls
    var series_html = '<div class="legend" style="display:flex;gap:12px;align-items:center;margin-bottom:8px;">';
    if (pts_phys.length) {
      series_html += '<div class="legend-item" style="display:flex;align-items:center;gap:4px;">' +
        '<span class="legend-dot" style="width:10px;height:10px;border-radius:5px;background:#028B82;flex:none"></span>' +
        '<span class="legend-val">Physical</span>' +
        '<span class="legend-toggle" style="cursor:pointer;color:var(--muted);font-size:11px;" data-toggle="phys">×</span>' +
        '</div>';
    }
    if (pts_demat.length) {
      series_html += '<div class="legend-item" style="display:flex;align-items:center;gap:4px;">' +
        '<span class="legend-dot" style="width:10px;height:10px;border-radius:5px;background:#006969;flex:none"></span>' +
        '<span class="legend-val">Demat</span>' +
        '<span class="legend-toggle" style="cursor:pointer;color:var(--muted);font-size:11px;" data-toggle="demat">×</span>' +
        '</div>';
    }
    if (pts_total.length) {
      series_html += '<div class="legend-item" style="display:flex;align-items:center;gap:4px;">' +
        '<span class="legend-dot" style="width:10px;height:10px;border-radius:5px;background:#F3CC00;flex:none"></span>' +
        '<span class="legend-val">Total</span>' +
        '<span class="legend-toggle" style="cursor:pointer;color:var(--muted);font-size:11px;" data-toggle="total">×</span>' +
        '</div>';
    }
    series_html += '</div>';

    return '<svg class="chart-svg" viewBox="0 0 ' + chartW + " " + chartH + '" role="img" aria-label="Shareholding trajectory">' +
      axesHtml +
      singleSnapshotGuide +
      (d_phys ? '<path d="' + d_phys + '" fill="none" stroke="#028B82" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>' : '') +
      (d_demat && pts_phys.length ? '<path d="' + d_demat + '" fill="none" stroke="#006969" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>' : '') +
      (d_total ? '<path d="' + d_total + '" fill="none" stroke="#007d73" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>' : '') +
      marks_phys + (pts_phys.length ? marks_demat : '') + marks_total +
      hits_phys +
      hits_demat +
      hits_total +
      '</svg>';
  }

  function intelResultsHtml(results, query) {
    var q = (query || "").trim();
    if (!q) {
      return '';
    }
    if (!results.length) {
      return '<div class="empty"><b>No matches</b>Nothing found for "' + esc(query) + '". Try a surname or initials.</div>';
    }
    return '<div class="table-wrap"><table><thead><tr><th>Shareholder</th><th>Classification</th><th>Physical</th><th>Demat</th><th>Total</th><th>Status</th></tr></thead><tbody>' +
      results.map(function (r) {
        var phys = r.physicalShares !== null && r.physicalShares !== undefined ? r.physicalShares : 0;
        var demat = r.dematShares !== null && r.dematShares !== undefined ? r.dematShares : 0;
        var tot = phys + demat;
        return '<tr data-key="' + esc(r.key) + '" style="cursor:pointer"><td class="row-title">' + esc(r.name) +
          "</td><td>" + esc(r.privateGroup ? r.privateGroup : (r.classification === "Public" ? "PUBLIC" : r.classification)) +
          "</td><td>" + (phys > 0 ? fmt(phys) : "-") + "</td><td>" + (demat > 0 ? fmt(demat) : "-") +
          "</td><td>" + (r.present !== false ? fmt(tot) + " · " + esc(r.date || "-") : "-") + "</td><td>" +
          (r.present !== false ? badge("Current", "b-ok") : badge("Not in latest report", "b-warn")) + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  function renderIntelligence(query, selectedKey) {
    setHead("Search", "Reporting " + (D ? D.meta.reportingDate : ""));
    if (selectedKey) { openProfile(selectedKey, query || ""); return; }
    /* The search input is created ONCE here. Typing only repaints the
       results container (debounced server search) - the input element,
       its value, caret and focus are never touched on keystrokes. */
    view.innerHTML = `
      <section class="directory">
        <div class="lookup">
          <svg class="lookup-art" viewBox="0 0 220 94" fill="none" aria-hidden="true">
            ${Array.from({length:13},(_,i)=>`<rect x="79" y="8" width="62" height="72" rx="8" transform="rotate(${(i-6)*10} 110 99)" fill="#f6fffc" stroke="#00877d" stroke-opacity="${.24+.1*(6-Math.abs(i-6))}"/>`).join("")}
            <rect x="79" y="8" width="62" height="72" rx="8" fill="#005958"/>
            <circle cx="110" cy="33" r="8" stroke="white" stroke-width="2"/>
            <path d="M95 57c0-17 30-17 30 0" stroke="white" stroke-width="2"/>
            <path d="M102 68h16" stroke="#ffda67" stroke-width="3" stroke-linecap="round"/>
          </svg>
          <h2>Find a <em>shareholder</em></h2>
          <div class="lookup-field">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m21 21-6-6"/></svg>
            <input id="intel-search" type="search" placeholder="Enter a name, surname or initials" value="${esc(query || "")}" aria-label="Search shareholders" autocomplete="off">
          </div>
          <p>Search across all reporting dates</p>
        </div>
        <div id="intel-results" aria-live="polite"></div>
      </section>`;

    var inp = document.getElementById("intel-search");
    var resultsEl = document.getElementById("intel-results");
    var activeIdx = -1, debounce = null;

    function setSearching(busy) {
      resultsEl.inert = busy;
      resultsEl.setAttribute("aria-busy", String(busy));
      inp.closest(".directory").classList.toggle("has-query", !!inp.value.trim());
    }

    function paintResults() {
      var q = inp.value.trim();
      setSearching(!!q);
      if (!q) {
        resultsEl.innerHTML = intelResultsHtml([], "");
        activeIdx = -1;
        return;
      }
      function apply(j) {
        if (inp.value.trim() !== q || document.getElementById("intel-search") !== inp) return;
        setSearching(false);
        resultsEl.innerHTML = intelResultsHtml(j.results || [], q);
        activeIdx = -1;
        bindRows();
      }
      if (searchCache[q]) { apply(searchCache[q]); return; }
      fetchJson("/api/db/search?q=" + encodeURIComponent(q)).then(function (j) {
        searchCache[q] = j;
        apply(j);
      }).catch(function (e) {
        if (inp.value.trim() === q && document.getElementById("intel-search") === inp) {
          setSearching(false);
          resultsEl.innerHTML = '<div class="empty"><b>Database unavailable</b>' + esc(e.message) + "</div>";
        }
      });
    }
    function openKey(k) {
      openProfile(k, inp.value);
    }
    function bindRows() {
      resultsEl.querySelectorAll("tr[data-key]").forEach(function (tr) {
        tr.addEventListener("click", function () { openKey(tr.getAttribute("data-key")); });
      });
    }
    function rows() { return resultsEl.inert ? [] : Array.prototype.slice.call(resultsEl.querySelectorAll("tr[data-key]")); }
    function markActive(i) {
      var rs = rows();
      rs.forEach(function (r, j) { r.classList.toggle("intel-active", j === i); });
      activeIdx = i;
    }

    inp.addEventListener("input", function () {
      clearTimeout(debounce);
      activeIdx = -1;
      if (!inp.value.trim()) { paintResults(); return; }
      setSearching(true);
      debounce = setTimeout(paintResults, 65);
    });
    inp.addEventListener("keydown", function (e) {
      var rs = rows();
      if (e.key === "Escape") {
        inp.value = "";
        paintResults();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        if (rs.length) markActive(Math.min(activeIdx + 1, rs.length - 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (rs.length) markActive(Math.max(activeIdx - 1, 0));
      } else if (e.key === "Enter") {
        e.preventDefault();
        var tr = rs[activeIdx] || rs[0];
        if (tr) openKey(tr.getAttribute("data-key"));
      }
    });
    if (query) paintResults();
    inp.focus();
  }

  var profileCache = {}, profToken = 0, searchCache = {};

  function openProfile(key, backQuery) {
    var token = ++profToken;
    currentRoute = "#shareholder/" + encodeURIComponent(key);
    setHash(currentRoute);
    markActive("intelligence");
    var cached = profileCache[key];
    if (cached && cached.summary) {
      renderProfileShell(cached.summary, null, backQuery);
      loadProfileSections(key, token);
      return;
    }
    view.innerHTML = messageLoadingHTML();
    fetchJson("/api/db/shareholder?key=" + encodeURIComponent(key) + "&part=trajectory").catch(()=>{});
    var pS = fetchJson("/api/db/shareholder?key=" + encodeURIComponent(key) + "&part=summary");
    pS.then(function (s) {
      if (token !== profToken) return null;
      profileCache[key] = profileCache[key] || {};
      profileCache[key].summary = s;
      renderProfileShell(s, null, backQuery);
      loadProfileSections(key, token);
    }).catch(function (e) { 
        if (token === profToken) {
            var msg = String(e.message || e);
            var title, detail;
            if (msg === "shareholder not found" || msg === "HTTP 404" || msg.indexOf("not found") >= 0) {
                title = "Shareholder record unavailable";
                detail = "The requested shareholder identity could not be found in Neon. The key may have changed or the record may no longer exist.";
            } else if (msg.indexOf("Database unavailable") >= 0 || msg.indexOf("connection") >= 0 || msg.indexOf("Failed to fetch") >= 0) {
                title = "Database connection failure";
                detail = "Live data could not be loaded from Neon. Check the backend DATABASE_URL configuration and reload.";
            } else {
                title = "Application error";
                detail = esc(msg);
            }
            setHead(title, "");
            view.innerHTML = '<div class="card"><h3>' + esc(title) + '</h3><p>' + detail + '</p></div>';
        }
    });
  }

  function fillTrajectorySection(h) {
    var chartEl = document.getElementById("prof-chart");
    if (chartEl) {
      var presentSnapshots = (h.snapshots || []).filter(function(e){return e.present;});
      var chartSub = chartEl.parentElement ? chartEl.parentElement.querySelector(".card-sub") : null;
      if (chartSub && presentSnapshots.length < 2) {
        chartSub.textContent = presentSnapshots.length === 1
          ? "One reporting date · trajectory line appears after the next Benpose report"
          : "No recorded holding snapshots are available for this shareholder";
      }
      const reports = h.snapshots || [];
      const byName = reports.some(e => e.nameOnly);
      if (chartSub) chartSub.textContent = byName
        ? "Name-only matches are unverified. Missing matches leave a gap."
        : presentSnapshots.length < 2 ? chartSub.textContent : "Shares by reporting date";
      const compact = reports.length && reports.length <= 5 && byName &&
        Date.parse(reports.at(-1).label) - Date.parse(reports[0].label) < 28 * 86400000;
      if (compact) {
        chartEl.innerHTML = holdingTimeline(reports);
        chartSub.textContent = "Shares by reporting date. Name-only matches are unverified.";
      } else {
        // Build controls bar (date range) outside the SVG, then the SVG itself
        var chartWrapper = document.createElement("div");
        chartWrapper.className = "trajectory-layout";
        var summary = document.createElement("div");
        summary.className = "trajectory-summary";
        chartWrapper.appendChild(summary);
        function updateSummary(items) {
          var known = items.filter(function(e){ return e.present && Number.isFinite(Number(e.shares)); });
          var first = known[0], last = known[known.length-1];
          var change = first && last ? Number(last.shares)-Number(first.shares) : null;
          summary.innerHTML = '<div><span>Latest holding</span><strong>' + (last ? fmt(last.shares) : '—') +
            '</strong><small>' + (last ? esc(last.label) : 'No data') + '</small></div>' +
            '<div><span>Change in range</span><strong>' + (change === null || known.length < 2 ? '—' : fmtSigned(change)) +
            '</strong><small>' + (known.length > 1 ? esc(first.label)+' to '+esc(last.label) : 'No comparison') + '</small></div>' +
            '<div><span>Reports</span><strong>' + fmt(known.length) + '</strong><small>Available in selected range</small></div>';
        }
        updateSummary(h.snapshots || []);
        var controls = document.createElement("div");
        controls.className = "chart-controls";
        controls.style.display = "flex";
        controls.style.gap = "8px";
        controls.style.flexWrap = "wrap";
        controls.style.marginBottom = "8px";

        var rangeLabels = { "1m": "1 month", "3m": "3 months", "6m": "6 months",
                            "1y": "1 year", "2y": "2 years", "all": "All available history" };
        var datedReports = reports.filter(function (e) {
          return e.present && Number.isFinite(Date.parse(e.label));
        });
        var firstDate = datedReports.length ? new Date(datedReports[0].label) : null;
        var lastDate = datedReports.length ? new Date(datedReports[datedReports.length - 1].label) : null;
        var minimumSpan = { '1m': 1, '3m': 3, '6m': 6, '1y': 12, '2y': 24 };
        var ranges = ['1m', '3m', '6m', '1y', '2y'].filter(function (range) {
          if (!firstDate || !lastDate) return false;
          var threshold = new Date(lastDate);
          threshold.setMonth(threshold.getMonth() - minimumSpan[range]);
          // Allow for missing weekly reports near a range boundary.
          threshold.setDate(threshold.getDate() + 21);
          return firstDate <= threshold;
        });
        ranges.push('all');
        ranges.forEach(function (range) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn small range-btn";
          btn.dataset.range = range;
          if (range === 'all') btn.classList.add("active");
          btn.textContent = rangeLabels[range];
          controls.appendChild(btn);
        });

        chartWrapper.appendChild(controls);
        var svgHolder = document.createElement("div");
        svgHolder.innerHTML = trajectorySvg({ snapshots: h.snapshots, weeklySeries: h.weeklySeries });
        var svgNode = svgHolder.querySelector("svg.chart-svg");
        if (svgNode) chartWrapper.appendChild(svgNode);
        chartEl.innerHTML = ""; // Clear existing content
        chartEl.appendChild(chartWrapper);

        // Bind range buttons
        var btns = chartEl.querySelectorAll(".range-btn");
        var allSnaps = h.snapshots || [];
        var latestDate = null;
        allSnaps.forEach(function (e) { if (e.label) latestDate = e.label; });
        btns.forEach(function (b) {
          b.addEventListener("click", function () {
            btns.forEach(function (x) { x.classList.remove("active"); });
            b.classList.add("active");
            var r = b.getAttribute("data-range");
            var filtered = filterTrajectoryByRange(chartEl, allSnaps, r, latestDate);
            if (filtered) updateSummary(filtered);
          });
        });

        // Bind legend toggle handlers (toggles live inside the SVG returned by trajectorySvg)
        bindLegendToggles(chartEl);
      }
    }
    var excEl = document.getElementById("prof-exc");
    if (excEl && h.exceptions && h.exceptions.length) {
      excEl.innerHTML = '<div class="note-box">' + h.exceptions.map(function (x) {
        return "<b>" + esc(x.type) + ":</b> " + esc(x.detail);
      }).join("<br>") + "</div>";
    }
  }

  // Toggle visibility of a chart series when its legend toggle is clicked.
  function bindLegendToggles(chartEl) {
    var toggles = chartEl.querySelectorAll(".legend-toggle");
    toggles.forEach(function (t) {
      t.addEventListener("click", function () {
        var mode = t.getAttribute("data-toggle");
        var path = null;
        if (mode === "phys") path = chartEl.querySelector("path[stroke='#028B82']");
        else if (mode === "demat") path = chartEl.querySelector("path[stroke='#006969']");
        else if (mode === "total") path = chartEl.querySelector("path[stroke='#F3CC00']");
        if (!path) return;
        var hidden = (path.style.display === "none");
        path.style.display = hidden ? "" : "none";
        t.textContent = hidden ? "×" : "Show";
      });
    });
  }

  function filterTrajectoryByRange(chartEl, allSnaps, range, latestDate) {
    if (!latestDate) return;
    var cutoff = null;
    var latest = new Date(latestDate);
    switch (range) {
      case "1m": cutoff = new Date(latest.getFullYear(), latest.getMonth() - 1, latest.getDate()); break;
      case "3m": cutoff = new Date(latest.getFullYear(), latest.getMonth() - 3, latest.getDate()); break;
      case "6m": cutoff = new Date(latest.getFullYear(), latest.getMonth() - 6, latest.getDate()); break;
      case "1y": cutoff = new Date(latest.getFullYear() - 1, latest.getMonth(), latest.getDate()); break;
      case "2y": cutoff = new Date(latest.getFullYear() - 2, latest.getMonth(), latest.getDate()); break;
      default: cutoff = null;
    }
    var filtered = allSnaps;
    if (cutoff) {
      filtered = allSnaps.filter(function (e) {
        var d = new Date(e.label);
        return d >= cutoff;
      });
    }
    // Re-render the SVG with filtered snapshots
    var svgHtml = trajectorySvg({ snapshots: filtered, weeklySeries: null });
    // Replace only the svg part inside chartEl
    var svgEl = chartEl.querySelector("svg.chart-svg");
    if (svgEl) {
      var wrap = document.createElement("div");
      wrap.innerHTML = svgHtml;
      var newSvg = wrap.querySelector("svg.chart-svg");
      if (newSvg) svgEl.replaceWith(newSvg);
    }
    // Re-bind legend toggles on the new SVG
    bindLegendToggles(chartEl);
    return filtered;
  }

  function fillHistoricalTable(h) {
    var histEl = document.getElementById("prof-history");
    if (!histEl || !h || !h.snapshots) return;
    var histRows = h.snapshots.map(function (e, i) {
      var prevE = i > 0 ? h.snapshots[i - 1] : null;
      var chg = "-";
      if (e.present && !e.nameOnly && prevE && !prevE.nameOnly && prevE.present) chg = fmtSigned(e.shares - prevE.shares);
      else if (e.present && !e.nameOnly && prevE && !prevE.nameOnly && !prevE.present) chg = "First / returned";
      return "<tr><td class=\"row-title\">" + esc(snapshotLabel(e)) + "</td><td>" +
        (e.present ? fmt(e.shares) : e.nameOnly ? "No unique match" : "No record") + "</td><td>" + chg + "</td><td>" +
        (e.present ? fmtPct(e.pct) : "-") + "</td><td>" + (e.present ? esc(e.category || "-") : "-") + "</td></tr>";
    }).join("");
    histEl.innerHTML = '<div class="table-wrap"><table><thead><tr><th>Reporting date</th><th>Shares held</th><th>Change</th><th>Ownership %</th><th>Classification</th></tr></thead><tbody>' +
      histRows + "</tbody></table></div>";
  }

  function fillGroupHistorySection(rows, snapshots) {
    var grpEl = document.getElementById("prof-group-content");
    if (!grpEl) return;
    grpEl.innerHTML = rows && rows.length
      ? '<div class="table-wrap"><table><thead><tr><th>Reporting date</th><th>Classification</th><th>Group holding</th><th>Individual</th></tr></thead><tbody>' +
        rows.map(function (g) {
          var e = snapshots ? snapshots.filter(function (x) { return x.snapshot === g.snapshot; })[0] : null;
          var indiv = (g.individual !== undefined && g.individual !== null) ? fmt(g.individual) : (e ? fmt(e.shares) : "-");
          return "<tr><td class=\"row-title\">" + esc(g.label) + "</td><td>" + esc(g.category || "-") +
            "</td><td>" + fmt(g.groupShares) + "</td><td>" + indiv + "</td></tr>";
        }).join("") + "</tbody></table></div>"
      : '<div class="empty"><b>No group history</b>Not classified under a group in indexed snapshots.</div>';
  }

  function sectionErrorFill(elId, label, e, token) {
    if (token !== profToken) return;
    var el = document.getElementById(elId);
    if (el) el.innerHTML = '<div class="empty"><b>Could not load ' + label + '</b>' +
      esc(String((e && e.message) || e)) + '<br><button class="btn small" type="button" onclick="location.reload()">Retry</button></div>';
  }

  // Load trajectory / movements / group history concurrently, each filling
  // its own card independently (one slow or failed section never blocks the
  // others, and loading placeholders always resolve to content or an error).
  function loadProfileSections(key, token) {
    fetchJson("/api/db/shareholder?key=" + encodeURIComponent(key) + "&part=trajectory").then(function (h) {
      if (token !== profToken) return;
      profileCache[key] = profileCache[key] || {};
      profileCache[key].trajectory = h;
      fillTrajectorySection(h);
      var sec = document.getElementById("prof-history-section");
      if (sec && sec.style.display !== "none") fillHistoricalTable(h);
    }).catch(function (e) { sectionErrorFill("prof-chart", "shareholding trajectory", e, token); });
    if (document.getElementById("prof-group-content")) fetchJson("/api/db/shareholder?key=" + encodeURIComponent(key) + "&part=grouphistory").then(function (g) {
      if (token !== profToken) return;
      var traj = (profileCache[key] || {}).trajectory;
      fillGroupHistorySection(g.groupHistory || [], traj ? traj.snapshots : null);
    }).catch(function (e) { sectionErrorFill("prof-group-content", "public group history", e, token); });
  }

  // "View Historical Data" reveals the snapshots table. The profile shell and
  // its section cards are left intact (this previously replaced the whole
  // view with a spinner whose target containers no longer existed).
  function loadShareholderHistory(key) {
    var token = profToken;
    var cachedTraj = (profileCache[key] || {}).trajectory;
    if (cachedTraj) { fillHistoricalTable(cachedTraj); return; }
    fetchJson("/api/db/shareholder?key=" + encodeURIComponent(key) + "&part=trajectory").then(function (h) {
      if (token !== profToken) return;
      profileCache[key] = profileCache[key] || {};
      profileCache[key].trajectory = h;
      fillTrajectorySection(h);
      fillHistoricalTable(h);
    }).catch(function (e) { sectionErrorFill("prof-history", "historical snapshots", e, token); });
  }

  function renderProfileShell(s, hist, backQuery) {
    var key = s.key;
    var isPrivateMember = Boolean(s.privateGroup && s.privateGroup !== "None - public");
    setHead("Search", s.name);
    // Defensive: ensure identifiers object exists even if backend omits it
    if (!s.identifiers) s.identifiers = s.idents || {pan: [], dpId: [], folio: []};

    // Physical/Demat bifurcation
    var physShares = s.physicalShares !== null && s.physicalShares !== undefined ? s.physicalShares : (s.historicalOnly ? null : 0);
    var dematShares = s.dematShares !== null && s.dematShares !== undefined ? s.dematShares : (s.historicalOnly ? null : 0);
    var catHoldingsHtml = "";
    if (s.categoryHoldings && Object.keys(s.categoryHoldings).length > 0) {
      var catEntries = Object.entries(s.categoryHoldings);
      catHoldingsHtml = "<div><dt>Holdings by category</dt><dd>" +
        catEntries.map(function (e) { return esc(e[0]) + ": " + fmt(e[1]); }).join(" · ") +
        "</dd></div>";
    }

    var kpis = [
      ["Total Shares", fmt(s.totalShares !== null && s.totalShares !== undefined ? s.totalShares : "-"), s.currentLabel || "", ""],
      ["Physical Shares", fmt(physShares), "Physical holding", ""],
      ["Demat Shares", fmt(dematShares), "Demat holding", ""],
      ["Previous Period", s.previousShares !== null && s.previousShares !== undefined ? fmt(s.previousShares) : "-", s.previousLabel || "No verified prior balance", "slate"],
      ["Net Change", s.netChange !== null && s.netChange !== undefined ? fmtSigned(s.netChange) : "-", s.netChange == null ? "No verified comparison" : "Latest vs previous snapshot", ""],
      ["Ownership %", fmtPct(s.pct), "At " + (s.currentLabel || "-"), "peach"]
    ];
    if (s.historicalOnly) {
      kpis = [
        ["Last recorded holding", fmt(s.lastRecordedShares), "As of " + s.lastSeen, ""],
        ["Latest report", "—", "Account not found in latest report", "slate"],
        ["Ownership %", "—", "Latest report", "peach"]
      ];
    }
    var kpiHtml = kpis.map(function (k) {
      return '<div class="kpi ' + k[3] + '"><div class="k-label">' + esc(k[0]) + '</div><div class="k-value">' +
        esc(k[1]) + '</div><div class="k-note">' + esc(k[2]) + "</div></div>";
    }).join("");
    var privateHistoryPanel = isPrivateMember
      ? '<div class="card profile-optional-card" id="prof-group-card"><div class="profile-optional-head"><div><h3>Public group history</h3><div class="card-sub">Individual vs group history per snapshot</div></div><button class="btn small profile-section-toggle" type="button" aria-expanded="false" aria-controls="prof-group">Show</button></div><div class="profile-panel-collapse" id="prof-group" data-collapsed="true"><div class="profile-panel-inner"><div id="prof-group-content">' + messageLoadingHTML() + '</div></div></div></div>'
      : "";

    view.innerHTML =
      '<div class="view-head"><div><h2>' + esc(s.name) + '</h2><p>' + esc(s.status) +
      (s.historicalOnly ? ' · Last seen ' + esc(s.lastSeen || "-") : ' · First seen ' + esc(s.firstAppearance || "-")) + '</p></div>' +
      '<div class="spacer"><button class="btn small" id="intel-back" type="button">← All Search Results</button>' +
      '<button class="btn small primary" id="view-history" type="button">View Historical Data →</button></div></div>' +
      '<dl class="detail-grid card" style="margin-bottom:16px">' +
      "<div><dt>Classification</dt><dd>" + esc(s.classification) + "</dd></div>" +
      "<div><dt>Public group</dt><dd>" + esc(s.privateGroup || "None") + "</dd></div>" +
      catHoldingsHtml +
      "<div><dt>PAN</dt><dd>" + esc((s.identifiers.pan || []).join(", ") || "No PAN on file") + "</dd></div>" +
      "<div><dt>DP ID</dt><dd>" + esc((s.identifiers.dpId || []).join(", ") || "-") + "</dd></div>" +
      "<div><dt>Folio</dt><dd>" + esc((s.identifiers.folio || []).join(", ") || "-") + "</dd></div>" +
      "<div><dt>Names seen</dt><dd>" + esc((s.namesSeen || []).join(" · ")) + "</dd></div></dl>" +
      '<div id="prof-exc"></div>' +
      '<div class="grid-kpis profile-kpis">' + kpiHtml + "</div>" +
      '<div class="card trajectory-card"><h3>Shareholding trajectory</h3><div class="card-sub">Current week only · gaps break the line (missing record ≠ zero)</div><div id="prof-chart">' + messageLoadingHTML() + '</div></div>' +
      '<div class="card" id="prof-history-section" style="display:none"><h3>Historical snapshots</h3><div class="card-sub">Ownership % uses total shares of that reporting date</div><div id="prof-history">' + messageLoadingHTML() + '</div></div>' +
      (privateHistoryPanel ? '<div class="profile-panels profile-panels-single">' + privateHistoryPanel + '</div>' : '');

    view.querySelectorAll(".profile-section-toggle").forEach(function(btn) {
      btn.addEventListener("click", function() {
        var panel = document.getElementById(btn.getAttribute("aria-controls"));
        if (!panel) return;
        var expanded = btn.getAttribute("aria-expanded") === "true";
        var open = !expanded;
        btn.setAttribute("aria-expanded", String(open));
        btn.textContent = open ? "Hide" : "Show";
        panel.setAttribute("data-collapsed", String(!open));
        panel.style.height = panel.getBoundingClientRect().height + "px";
        panel.offsetHeight;
        panel.style.height = open ? panel.scrollHeight + "px" : "0px";
        panel.style.opacity = open ? "1" : "0";
        panel.style.transform = open ? "translateY(0)" : "translateY(-3px)";
        function settleHeight(ev) {
          if (ev.target !== panel || ev.propertyName !== "height") return;
          panel.removeEventListener("transitionend", settleHeight);
          if (btn.getAttribute("aria-expanded") === "true") panel.style.height = "auto";
        }
        panel.addEventListener("transitionend", settleHeight);
      });
    });

    var back = document.getElementById("intel-back");
    if (back) back.addEventListener("click", function (e) {
      e.preventDefault();
      currentRoute = "#intelligence";
      setHash("#intelligence");
      renderIntelligence(backQuery || "", null);
    });
    var viewHist = document.getElementById("view-history");
    if (viewHist) viewHist.addEventListener("click", function (e) {
      e.preventDefault();
      viewHist.disabled = true;
      var histSection = document.getElementById("prof-history-section");
      if (histSection) histSection.style.display = "block";
      loadShareholderHistory(key);
    });
    if (hist) fillProfileHistory(hist);
  }

  function fillProfileHistory(h) {
    fillTrajectorySection(h);
    fillHistoricalTable(h);
    fillGroupHistorySection(h.groupHistory || [], h.snapshots || null);
  }

  /* ---------------- Region ---------------- */
  var REG = null;
  var regF = { date: null, cls: "ALL", range: "all" };
  var REG_RANGES = { "all": null, "lt1k": [0, 1000], "1k10k": [1000, 10000], "10k1l": [10000, 100000], "gt1l": [100000, Infinity] };

  function loadRegion() {
    if (REG) return Promise.resolve(REG);
    return fetchJson("/api/db/snapshots").then(function (j) { REG = { meta: { snapshots: j.snapshots } }; return REG; });
  }
  function regPass(i, date, cls, range) {
    var sh = i.shares[date];
    if (sh === null || sh === undefined) return false;
    if (cls === "public" && i.privateGroup) return false;
    if (cls.indexOf("private:") === 0 && i.privateGroup !== cls.slice(8)) return false;
    var rg = REG_RANGES[range];
    if (rg && (sh < rg[0] || sh >= rg[1])) return false;
    return true;
  }
  function regAgg(rows, date) {
    var byCity = {}, byState = {}, totalShares = 0, privShares = 0, pubShares = 0, privN = 0, pubN = 0;
    rows.forEach(function (i) {
      var sh = i.shares[date];
      totalShares += sh;
      if (i.privateGroup) { privShares += sh; privN++; } else { pubShares += sh; pubN++; }
      var ck = i.city ? i.city : (i.level === "country" ? i.country : null);
      if (ck) {
        var c = byCity[ck] = byCity[ck] || { name: ck, holders: 0, shares: 0, state: i.state, country: i.country };
        c.holders++; c.shares += sh;
      }
      if (i.state) {
        var s = byState[i.state] = byState[i.state] || { name: i.state, holders: 0, shares: 0, privN: 0, pubN: 0, privShares: 0, pubShares: 0 };
        s.holders++; s.shares += sh;
        if (i.privateGroup) { s.privShares += sh; s.privN++; } else { s.pubShares += sh; s.pubN++; }
      }
    });
    return { byCity: byCity, byState: byState, totalShares: totalShares, privShares: privShares, pubShares: pubShares, privN: privN, pubN: pubN };
  }

  function renderRegion() {
    setHead("Region", "Reporting " + (D ? D.meta.reportingDate : ""));
    Promise.all([loadRegion(), fetchJson("/api/db/groups")]).then(function (res) {
      var H = res[0];
      D.groups = res[1].groups;
      var groups = {};
      D.groups.forEach(function (g) {
        groups[g.name] = 1;
      });
      function regionClassification(label) {
        if (Object.hasOwn(groups, label)) return "PUBLIC GROUP - " + label.toUpperCase();
        return label === "Public" ? "PUBLIC" : label;
      }
      function regDropdown(id, options) {
        var cur = options.filter(function (o) { return o.v === regF[id]; })[0] || options[0];
        return '<div class="reg-dd" data-dd="' + id + '"><button type="button" class="reg-btn" aria-haspopup="listbox" aria-expanded="false"><span>' +
          esc(cur.t) + '</span><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>' +
          '<div class="reg-menu" role="listbox" hidden>' +
          options.map(function (o) {
            return '<button type="button" class="reg-opt' + (o.v === regF[id] ? " sel" : "") + '" data-val="' + esc(o.v) + '">' + esc(o.t) + "</button>";
          }).join("") + "</div></div>";
      }
      var dateOptions = H.meta.snapshots.map(function (s) { return { v: s.id, t: s.label }; });
      if (dateOptions.length && !dateOptions.some(function (o) { return o.v === regF.date; })) {
        regF.date = dateOptions[dateOptions.length - 1].v;
      }
      var classOptions = [{ v: "ALL", t: "All shareholders" }, { v: "public", t: "Public only" }]
        .concat(Object.keys(groups).sort().map(function (g) { return { v: "private:" + g, t: g }; }));
      var rangeOptions = [{ v: "all", t: "All ranges" }, { v: "lt1k", t: "Under 1,000" },
        { v: "1k10k", t: "1,000 - 10,000" }, { v: "10k1l", t: "10,000 - 1,00,000" }, { v: "gt1l", t: "Over 1,00,000" }];
      view.innerHTML =
        '<div class="view-head"><div><h2>Region</h2><p>Geographical distribution of shareholders. Markers sit at city centroids - individual addresses are never plotted.</p></div></div>' +
        '<div class="toolbar">' +
        '<label class="tb-label">Reporting date</label>' + regDropdown("date", dateOptions) +
        '<label class="tb-label">Shareholders</label>' + regDropdown("cls", classOptions) +
        '<label class="tb-label">Holding range</label>' + regDropdown("range", rangeOptions) +
        "</div>" +
        '<section class="geo-panel" aria-label="City distribution">' +
        '<div class="geo-head"><div><h3>City distribution</h3><span id="geo-caption" aria-live="polite">Loading cities…</span></div>' +
        '<div class="geo-switch" role="group" aria-label="Size markers by"><button aria-pressed="true" data-size="shares">Shares</button><button aria-pressed="false" data-size="holders">Holders</button></div></div>' +
        '<div class="geo-layout"><aside id="geo-ranks"></aside><div class="geo-frame"><div id="region-map" aria-label="Shareholder locations by city"></div>' +
        '<button id="geo-reset" type="button" hidden><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/></svg>All cities</button><button type="button" id="geo-focus" hidden>Focus</button></div></div></section>' +
        '<div id="region-results" style="margin-top:18px"></div>';

      var resultsEl = document.getElementById("region-results");

      let regMap, regLayer, regSel, latest, request = 0;
      let metric = "shares";
      const reset = document.getElementById("geo-reset");
      const caption = document.getElementById("geo-caption");
      const switches = view.querySelectorAll(".geo-switch button");
      function fitCities() {
        if (!regLayer) return;
        const bounds = regLayer.getBounds();
        if (bounds.isValid()) regMap.fitBounds(bounds, {padding:[48,44],maxZoom:7,animate:false});
        else regMap.setView([21.5,79.5],4);
      }
      const focusMap = document.getElementById("geo-focus");
      const ranks = document.getElementById("geo-ranks");
      function focusCities(){
        if (!regLayer) return;
        const bounds = regLayer.getBounds();
        if (!bounds.isValid() || regLayer.getLayers().length < 5) return fitCities();
        const zoom = Math.min(8, regMap.getBoundsZoom(bounds,false,L.point(56,56)) + 1);
        const points = regLayer.getLayers().map(m=>m.getLatLng());
        const median = field => points.map(p=>p[field]).sort((a,b)=>a-b)[Math.floor(points.length/2)];
        regMap.setView([median("lat"),median("lng")], zoom, {animate:false});
      }
      focusMap.onclick = focusCities;
      reset.onclick = fitCities;
      switches.forEach(button => button.onclick = function () {
        metric = button.dataset.size;
        switches.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
        if (latest) drawCities(latest);
      });
      function initMap() {
        var el = document.getElementById("region-map");
        if (!el || typeof L === "undefined") {
          if (el) el.innerHTML = '<div class="chart-empty" style="height:100%;display:flex;align-items:center;justify-content:center">Map tiles unavailable offline - regional tables below remain fully functional.</div>';
          return;
        }
        regMap = L.map("region-map", {zoomSnap:0.25, zoomControl:false}).setView([21.5, 79.5], 4);
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          referrerPolicy: "strict-origin", maxZoom: 10,
          attribution: '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">&copy; OpenStreetMap contributors</a>'
        }).addTo(regMap);
        L.control.zoom({position:"topright"}).addTo(regMap);
        regLayer = L.featureGroup().addTo(regMap);
      }

      function drawCities(data) {
        if (!regLayer) {
          caption.textContent = "City totals are available below";
          return;
        }
        regLayer.clearLayers();
        const cities = data.cities.filter(c => data.cityCoords[c.name]).sort((a,b) => b[metric]-a[metric]);
        reset.hidden = !cities.length;
        focusMap.hidden = cities.length < 5;
        ranks.innerHTML = cities.length ? '<h4>Top cities by '+metric+'</h4>' : '<h4>No cities to display</h4>';
        caption.textContent = cities.length ? fmt(cities.length) + " cities mapped · Larger circles indicate more " + metric : "No mapped cities for these filters";
        const peak = cities.length ? Math.max(1,cities[0][metric]) : 1;
        cities.forEach((c,index) => {
          const radius = 5 + 19 * Math.sqrt(c[metric] / peak);
          const marker = L.circleMarker(data.cityCoords[c.name], {
            radius, color:"#fff", weight:1.6, fillColor:"#00776f", fillOpacity:.78, className:"geo-marker"
          });
          marker.bindTooltip("<b>" + esc(c.name) + "</b> · " + fmt(c[metric]) + " " + metric,{direction:"top",offset:[0,-radius],className:"geo-tip"});
          marker.bindPopup("<b>" + esc(c.name) + "</b><br>" + fmt(c.holders) + " holders · " + fmt(c.shares) + " shares");
          marker.on("mouseover", () => marker.setStyle({fillColor:"#004b4b",color:"#f3cc00"}));
          marker.on("mouseout", () => marker.setStyle({fillColor:"#00776f",color:"#fff"}));
          marker.on("click", function () { marker.closeTooltip(); regSel = {kind:"city",name:c.name}; paintDetail(); });
          marker.addTo(regLayer);
          if (index < 6) {
            const btn=document.createElement("button");
            btn.type="button";
            btn.innerHTML=`<span>${esc(c.name)}</span><strong>${fmt(c[metric])}</strong><i style="width:${100*c[metric]/peak}%"></i>`;
            btn.onclick=()=>{
              regMap.setView(marker.getLatLng(),8,{animate:false});
              marker.openPopup();
              regSel={kind:"city",name:c.name};
              paintDetail();
            };
            ranks.append(btn);
          }
        });
      }

      function paint() {
        const ticket = ++request;
        regSel = null;
        latest = null;
        if (regLayer) regLayer.clearLayers();
        caption.textContent = "Loading cities…";
        reset.hidden = true;
        resultsEl.innerHTML = "";
        fetchJson("/api/db/region?date=" + encodeURIComponent(regF.date) + "&cls=" + encodeURIComponent(regF.cls) + "&range=" + encodeURIComponent(regF.range)).then(function (R) {
        if (ticket !== request || !resultsEl.isConnected) return;
        var date = regF.date;
        var snap = { totalShares: R.meta.totalShares };
        var cityList = R.cities;
        var stateList = R.states.filter(function (s) { return s.name !== "Unclassified" && !R.countryCoords[s.name]; });
        var countries = {};
        R.states.forEach(function (s) {
          if (s.name === "Unclassified") return;
          var country = R.countryCoords[s.name] ? s.name : "India";
          if (!countries[country]) countries[country] = { holders: 0, shares: 0 };
          countries[country].holders += s.holders;
          countries[country].shares += s.shares;
        });
        var countryRows = Object.keys(countries).sort(function (a, b) { return countries[b].shares - countries[a].shares; }).map(function (name) {
          var c = countries[name];
          return '<tr><td class="row-title">' + esc(name) + '</td><td>' + fmt(c.holders) + '</td><td>' + fmt(c.shares) + '</td><td>' + fmtPct(c.shares / snap.totalShares * 100) + '</td></tr>';
        }).join("");

        latest = R;
        drawCities(R);
        focusCities();

        var kpis = [
          ["Countries", fmt(Object.keys(countries).length), "With identified shareholders", ""],
          ["States", fmt(stateList.length), "Identified states", "slate"],
          ["Cities", fmt(cityList.length), "Cities in results", ""],
          ["Unclassified", fmt(R.meta.unclassifiedHolders), fmt(R.meta.unclassifiedShares) + " shares · address missing/unusable", "peach"]
        ];
        var kpiHtml = kpis.map(function (k, index) {
          return '<button type="button" aria-haspopup="dialog" data-region-tile="' + index + '" class="kpi ' + k[3] + '"><div class="k-label">' + esc(k[0]) + '</div><div class="k-value">' +
            esc(k[1]) + '</div><div class="k-note">' + esc(k[2]) + "</div></button>";
        }).join("");

        var stateRows = stateList.slice(0, 15).map(function (s) {
          return '<tr data-state="' + esc(s.name) + '" style="cursor:pointer"><td class="row-title">' + esc(s.name) +
            "</td><td>" + fmt(s.holders) + "</td><td>" + fmt(s.shares) + "</td><td>" +
            fmtPct(snap ? s.shares / snap.totalShares * 100 : null) + "</td><td>" + fmt(s.privN) + " / " + fmt(s.pubN) + "</td></tr>";
        }).join("");
        var cityRows = cityList.slice(0, 15).map(function (c) {
          return '<tr data-city="' + esc(c.name) + '" style="cursor:pointer"><td class="row-title">' + esc(c.name) +
            "</td><td>" + esc(c.state || c.country) + "</td><td>" + fmt(c.holders) + "</td><td>" + fmt(c.shares) + "</td><td>" +
            fmtPct(snap ? c.shares / snap.totalShares * 100 : null) + "</td></tr>";
        }).join("");

        // Historical comparison (previous register snapshot vs selected date)
        var hRows = R.historical.map(function (e) {
          return "<tr><td class=\"row-title\">" + esc(e.state) + "</td><td>" + fmt(e.prevN) + " / " + fmt(e.prevShares) +
            "</td><td>" + fmt(e.curN) + " / " + fmt(e.curShares) + '</td><td><span class="' +
            (e.change > 0 ? "yes" : e.change < 0 ? "due-overdue" : "") + '">' +
            fmtSigned(e.change) + "</span></td></tr>";
        }).join("");

        resultsEl.innerHTML =
          '<div class="grid-kpis">' + kpiHtml + "</div>" +
          '<div class="card"><h3>By Country</h3><div class="card-sub">Identified shareholder locations</div><div class="table-wrap"><table><thead><tr><th>Country</th><th>Holders</th><th>Shares</th><th>% of company</th></tr></thead><tbody>' + countryRows + '</tbody></table></div></div>' +
          '<div id="region-detail"></div>' +
          '<div class="grid-2">' +
          '<div class="card"><h3>By State</h3><div class="card-sub">Top 15 · select a row for detail</div><div class="table-wrap"><table><thead><tr><th>State</th><th>Holders</th><th>Shares</th><th>% of company</th><th>PUBLIC GROUP / PUBLIC</th></tr></thead><tbody>' + stateRows + "</tbody></table></div></div>" +
          '<div class="card"><h3>By City</h3><div class="card-sub">Top 15 by shares · select a row for detail</div><div class="table-wrap"><table><thead><tr><th>City</th><th>State</th><th>Holders</th><th>Shares</th><th>% of company</th></tr></thead><tbody>' + cityRows + "</tbody></table></div></div>" +
          "</div>" +
          (hRows ? '<div class="card"><h3>Historical comparison</h3><div class="card-sub">Previous register snapshot vs selected reporting date · state holders / shares</div>' +
          '<div class="table-wrap"><table><thead><tr><th>State</th><th>Previous (holders / shares)</th><th>Selected date (holders / shares)</th><th>Share change</th></tr></thead><tbody>' + hRows + "</tbody></table></div></div>" : "") +
          '<div class="note-box">' + fmt(R.meta.unclassifiedHolders) + ' unclassified holders on ' + esc(date) +
          '. Locations are derived from BO addresses. Total shares in this report (' +
          fmt(snap.totalShares) + ").</div>";

        resultsEl.querySelectorAll("[data-region-tile]").forEach(tile => {
          tile.onclick = async () => {
            const n = Number(tile.dataset.regionTile);
            const modal = document.createElement("dialog");
            modal.className = "region-list";
            modal.setAttribute("aria-labelledby", "region-list-title");
            modal.innerHTML = `<header><div><h2 id="region-list-title">${n === 3 ? "Unclassified holders" : kpis[n][0]}</h2>
              <small>${esc(date)} &middot; ${esc(kpis[n][1])} results</small></div>
              <button class="btn small" type="button">Close</button></header><section>Loading…</section>`;
            resultsEl.appendChild(modal);
            modal.querySelector("button").onclick = () => modal.close();
            modal.onclick = e => { if (e.target === modal) modal.close(); };
            modal.onclose = () => modal.remove();
            modal.showModal();
            const body = modal.querySelector("section");
            try {
              let heads = [kpis[n][0], "Holders", "Shares", "% of company"];
              let rows;
              if (n === 3) {
                const params = new URLSearchParams({date, cls:regF.cls, range:regF.range, kind:"unclassified", name:"Unclassified"});
                const data = await fetchJson("/api/db/region-detail?" + params);
                heads = ["Shareholder", "Classification", "Shares"];
                rows = data.top.map(r => [r.name, regionClassification(r.classification) || "—", fmt(r.shares)]);
              } else {
                const list = [Object.entries(countries).map(([name,c]) => ({name,...c})),stateList,cityList][n];
                if (n === 2) heads.splice(1,0,"State or country");
                rows = list.slice().sort((a,b) => b.shares-a.shares).map(r =>
                  [r.name, ...(n === 2 ? [r.state || r.country || "—"] : []), fmt(r.holders), fmt(r.shares), fmtPct(r.shares/snap.totalShares*100)]);
              }
              body.innerHTML = rows.length ? `<table><thead><tr>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead>
                <tbody>${rows.map(row=>`<tr>${row.map(c=>`<td>${esc(String(c))}</td>`).join("")}</tr>`).join("")}</tbody></table>`
                : "No results for these filters.";
            } catch (err) { body.textContent = "Could not load this breakdown. Please try again."; }
          };
        });
        resultsEl.querySelectorAll("tr[data-state]").forEach(function (tr) {
          tr.addEventListener("click", function () { regSel = { kind: "state", name: tr.getAttribute("data-state") }; paintDetail(); });
        });
        resultsEl.querySelectorAll("tr[data-city]").forEach(function (tr) {
          tr.addEventListener("click", function () { regSel = { kind: "city", name: tr.getAttribute("data-city") }; paintDetail(); });
        });
        paintDetail();
        }).catch(function (e) {
          if (ticket !== request) return;
          caption.textContent = "City data unavailable";
          resultsEl.innerHTML = '<div class="card"><h3>Database unavailable</h3><p>' + esc(e.message) + "</p></div>";
        });
      }

      function paintDetail() {
        var el = document.getElementById("region-detail");
        if (!el || !regSel) { if (el) el.innerHTML = ""; return; }
        fetchJson("/api/db/region-detail?date=" + encodeURIComponent(regF.date) +
          "&cls=" + encodeURIComponent(regF.cls) + "&range=" + encodeURIComponent(regF.range) +
          "&kind=" + encodeURIComponent(regSel.kind) + "&name=" + encodeURIComponent(regSel.name)).then(function (d) {
          var snapL = (H.meta.snapshots.filter(function (s) { return s.id === regF.date; })[0] || {}).label || regF.date;
          el.innerHTML =
            '<div class="card"><h3>' + esc(d.name) + "</h3>" +
            '<div class="card-sub">' + esc(snapL) + " · " + fmt(d.holders) + " shareholders · " + fmt(d.shares) + " shares · " +
            fmtPct(d.pct) + ' of company</div>' +
            '<dl class="detail-grid"><div><dt>Public Groups</dt><dd>' + fmt(d.privN) + " · " + fmt(d.privShares) + " shares</dd></div>" +
            "<div><dt>Public holders</dt><dd>" + fmt(d.pubN) + " · " + fmt(d.pubShares) + " shares</dd></div></dl>" +
            '<div class="table-wrap"><table><thead><tr><th>Largest shareholders</th><th>Shares</th><th>Classification</th></tr></thead><tbody>' +
            d.top.map(function (i) {
              return "<tr><td class=\"row-title\">" + esc(i.name) + "</td><td>" + fmt(i.shares) + "</td><td>" +
                esc(regionClassification(i.classification)) + "</td></tr>";
            }).join("") + "</tbody></table></div></div>";
        }).catch(function (e) {
          el.innerHTML = '<div class="card"><h3>Database unavailable</h3><p>' + esc(e.message) + "</p></div>";
        });
      }

      function closeDrops(except) {
        document.querySelectorAll(".reg-dd.open").forEach(function (d) {
          if (d !== except) {
            d.classList.remove("open");
            d.querySelector(".reg-menu").hidden = true;
            d.querySelector(".reg-btn").setAttribute("aria-expanded", "false");
          }
        });
      }
      if (!window.__regDockBound) {
        window.__regDockBound = true;
        document.addEventListener("click", function (e) {
          if (!e.target.closest || !e.target.closest(".reg-dd")) closeDrops(null);
        });
      }
      document.querySelectorAll(".reg-dd").forEach(function (dd) {
        var btn = dd.querySelector(".reg-btn"), menu = dd.querySelector(".reg-menu"), key = dd.getAttribute("data-dd");
        btn.addEventListener("click", function (e) {
          e.stopPropagation();
          var open = dd.classList.contains("open");
          closeDrops(dd);
          dd.classList.toggle("open", !open);
          menu.hidden = open;
          btn.setAttribute("aria-expanded", String(!open));
        });
        menu.querySelectorAll(".reg-opt").forEach(function (opt) {
          opt.addEventListener("click", function () {
            regF[key] = opt.getAttribute("data-val");
            btn.querySelector("span").textContent = opt.textContent;
            menu.querySelectorAll(".reg-opt").forEach(function (o) { o.classList.toggle("sel", o === opt); });
            dd.classList.remove("open");
            menu.hidden = true;
            btn.setAttribute("aria-expanded", "false");
            paint();
          });
        });
      });
      initMap();
      paint();
    }).catch(function (err) {
      console.error("Region load/render failed:", err);
      dbErrorView(err.message);
    });
  }

  /* ---------------- Upload Benpos ---------------- */
  function toast(msg, isErr) {
    var stack = document.getElementById("toasts");
    if (!stack) return;
    var t = document.createElement("div");
    t.className = "toast" + (isErr ? " err" : "");
    t.textContent = msg;
    stack.appendChild(t);
    setTimeout(function () { t.remove(); }, 8000);
  }
  function openRegisterTool(index,title,weeks) {
    const dlg=document.createElement("dialog");
    dlg.className="region-list register-tool";
    dlg.setAttribute("aria-labelledby","tool-title");
    dlg.innerHTML=`<header><div><h2 id="tool-title">${esc(title)}</h2></div>
      <button class="btn small">Close</button></header><section aria-live="polite">Checking register…</section>`;
    const body=dlg.querySelector("section"), close=dlg.querySelector("button");
    close.onclick=()=>dlg.close();
    dlg.oncancel=e=>{if(close.disabled)e.preventDefault();};
    dlg.onclose=()=>dlg.remove();
    document.body.append(dlg);
    dlg.showModal();
    if(index===2) return uploadCentre(body,close);
    fetch("/api/db/register-checks",{cache:"no-store"}).then(async response=>{
      if(!response.ok) throw Error();
      const d=await response.json();
      if(index===0){
        const balanced=d.validated && d.rows===d.expected && d.shares===d.total && !d.duplicates && !d.unknown;
        body.innerHTML=`<h3>${esc(d.date)} · ${balanced?"Register reconciled":"Review required"}</h3>
          ${toolRows([["Records",fmt(d.rows)+" / "+fmt(d.expected)],["Shares",fmt(d.shares)+" / "+fmt(d.total)],
            ["Repeated shareholder IDs",fmt(d.duplicates)],["Unknown group names",fmt(d.unknown)]])}
          <h3>Identity and location checks</h3>
          ${toolRows([["No valid PAN on file",fmt(d.missing)],["Multiple PANs on file",fmt(d.multiple)],["Unclassified locations",fmt(d.locations)]])}
          <p>Counts can overlap. Missing details do not change share totals.</p>`;
        return;
      }
      if(weeks.length!==2 || weeks[1].date!==d.date){
        body.textContent="Two consecutive reports are needed. Refresh if a report was just added.";
        return;
      }
      const [prev,now]=weeks;
      const alerts=[...d.events];
      for(const key of new Set([...Object.keys(prev.groups),...Object.keys(now.groups)])){
        const a=prev.groups[key], b=now.groups[key];
        if (!a || !b) continue;
        const change=b.shares-a.shares;
        if(Math.abs(change)>=100000){
          const kind=key==="physical shareholder" ? "PHYSICAL" : key==="public" ? "PUBLIC" : "PUBLIC GROUP";
          alerts.push({name:(b||a).label,kind,change});
        }
      }
      alerts.sort((a,b)=>Math.abs(b.change)-Math.abs(a.change));
      body.innerHTML=`<h3>${esc(prev.date)} → ${esc(now.date)}</h3>
        <p>Changes of at least 1,00,000 shares. ${d.accounts?"Account entries and exits use register IDs.":"Only category totals are comparable for these dates."}</p>
        ${alerts.length ? `<div class="table-wrap"><table class="alert-table">
          <thead><tr><th>Category</th><th>Name</th><th>Share change</th></tr></thead>
          <tbody>${alerts.map(a=>`<tr><td><span>${esc(a.kind)}</span></td>
            <td class="row-title">${esc(a.name)}</td>
            <td class="${a.change>0?'yes':'due-overdue'}">${fmtSigned(a.change)}</td></tr>`).join("")}</tbody>
          </table></div>` : "No changes reached the threshold."}
        <p>Category alerts compare matching names only. Changes may include reclassifications and do not confirm trades.</p>`;
    }).catch(()=>{body.textContent="Register checks unavailable. Close and reopen to retry.";});
  }

  function toolRows(rows){
    return rows.map(([label,value])=>`<div class="check-row"><span>${esc(String(label))}</span><strong>${esc(String(value))}</strong></div>`).join("");
  }

  function uploadCentre(body,close){
    body.innerHTML=`<button class="bo-drop" type="button"><strong>Drop a raw BO workbook here</strong><br>or choose an .xlsx file</button>
      <input type="file" hidden accept=".xlsx"><div class="bo-result">SEAI Filter and SEAI Compare run before approval. Previewing leaves the register unchanged.</div>`;
    const drop=body.querySelector("button"), input=body.querySelector("input"), out=body.querySelector(".bo-result");
    drop.onclick=()=>input.click();
    input.onchange=()=>{if(input.files[0]) run(input.files[0]);input.value="";};
    drop.ondragover=e=>{e.preventDefault();drop.classList.add("over");};
    drop.ondragleave=()=>drop.classList.remove("over");
    drop.ondrop=e=>{
      e.preventDefault();drop.classList.remove("over");
      if(!drop.disabled && e.dataTransfer.files.length===1) run(e.dataTransfer.files[0]);
    };
    async function run(file,approval){
      if(drop.disabled)return;
      if(!/\.xlsx$/i.test(file.name)){out.textContent="Choose a raw .xlsx workbook.";return;}
      drop.disabled=true;
      close.disabled=!!approval;
      out.textContent=approval?"Publishing the approved register…":"Checking identities, group assignments and share totals…";
      try{
        const base64=await new Promise((resolve,reject)=>{
          const reader=new FileReader();
          reader.onload=()=>resolve(reader.result.split(",")[1]);
          reader.onerror=()=>reject(Error("Unable to read the file."));
          reader.readAsDataURL(file);
        });
        const reply=await fetch("/api/upload",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({filename:file.name,base64,action:approval?"publish":"preview",approval})});
        const result=await reply.json();
        if(!result.ok){out.textContent=result.error;return;}
        if(approval){location.reload();return;}
        const r=result.report,c=r.compare;
        out.innerHTML=`<h3>${esc(c.previous_date)} → ${esc(r.snapshot)}</h3><p>${esc(file.name)} · Preview only</p>
          ${toolRows([["Records",fmt(r.records)],["Shares",fmt(r.shares)],["Grouped records",fmt(r.grouped)],
            ["Missing or invalid PAN",fmt(r.missing_pan)],["Repeated account and PAN pairs",fmt(r.repeated_accounts)],
            ["Unclassified locations",fmt(r.missing_location)],["Matched accounts",fmt(c.matched)],
            ["New / exited accounts",fmt(c.new)+" / "+fmt(c.exited)],["Changed classifications",fmt(c.changed_classifications)],
            ["Net shares",fmtSigned(Number(c.net_change))]])}
          <p>Totals reconcile. Review identity warnings before making this the current register.</p>
          <button class="btn primary">Approve and publish</button>`;
        const publish=out.querySelector("button");
        if(!c.matched || Number(c.net_change)!==0){
          const warning=document.createElement("label");
          warning.className="bo-warning";
          warning.innerHTML=`<input type="checkbox"><span>${!c.matched?"No accounts matched the previous register. ":""}${Number(c.net_change)!==0?"Total shares changed. ":""}I have checked these differences against the source workbook.</span>`;
          publish.before(warning);
          publish.disabled=true;
          warning.querySelector("input").onchange=e=>{publish.disabled=!e.target.checked;};
        }
        publish.onclick=()=>run(file,result.approval);
      }catch(error){out.textContent=approval?"Publication status unknown. Refresh and check the reporting date before retrying.":"Preview failed. Please try again.";}
      finally{drop.disabled=false;close.disabled=false;}
    }
  }

  function dbErrorView(msg) {
    setHead("Database Unavailable", "Neon connection required");
    view.innerHTML = '<div class="card"><h3>Database connection unavailable</h3><p>' + esc(msg) + '</p><p>Live data could not be loaded from Neon. No stale local data is being shown. Check the backend DATABASE_URL configuration and reload.</p></div>';
  }
  // In-memory cache of read-only GET promises: module navigation reuses
  // already-fetched data instead of refetching identical endpoints (groups
  // and snapshots were being refetched on every Private/Region visit).
  // Rejections are evicted so failures stay retryable; a successful upload
  // reloads the page, which resets this cache. Server responses are also
  // TTL-cached, so repeat navigation is instant with no duplicate requests.
  var _fetchCache = {};
  function fetchJson(url) {
    if (_fetchCache[url]) return _fetchCache[url];
    var ctrl = ("AbortController" in window) ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 15000) : null;
    var p = fetch(url, ctrl ? { signal: ctrl.signal } : undefined).then(function (r) {
      if (timer) clearTimeout(timer);
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.error || ("HTTP " + r.status)); });
      return r.json();
    }).catch(function (e) {
      if (timer) clearTimeout(timer);
      if (e && e.name === "AbortError") throw new Error("Request timed out after 15s — please retry");
      throw e;
    });
    _fetchCache[url] = p;
    p.catch(function () { if (_fetchCache[url] === p) delete _fetchCache[url]; });
    return p;
  }

  setupDisplayName();
  // Share in-flight requests with navigation. Failed reads are retried on demand.
  const initialOverview = fetchJson("/api/db/overview");
  fetchJson("/api/db/groups").catch(()=>{});
  initialOverview.then(function (j) {
    D = j;
    document.getElementById("side-foot-date").textContent = D.meta.reportingDate.replace(/-/g, " ");
    routeFromHash();
    loadRegion().then(region=>{
      const last=region.meta.snapshots.at(-1);
      if (last && D===j) return fetchJson("/api/db/region?date="+encodeURIComponent(last.id)+"&cls=ALL&range=all");
    }).catch(()=>{});
  }).catch(function (e) {
    dbErrorView(e.message);
  });
})();
