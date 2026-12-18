/* Small things that make a tap feel answered (DESIGN.md). Every page works without this file; it only
   adds to plain links and forms. */
(function () {
  "use strict";
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function toast(text, kind) {
    var box = document.querySelector(".toasts");
    if (!box) { box = document.createElement("div"); box.className = "toasts"; box.setAttribute("role", "status"); document.body.appendChild(box); }
    var t = document.createElement("div"); t.className = "toast" + (kind ? " " + kind : ""); t.textContent = text;
    box.appendChild(t); setTimeout(function () { t.remove(); }, 5000);
  }
  window.appToast = toast;

  // A form answers at once: its button spins and cannot be sent twice.
  document.addEventListener("submit", function (e) {
    var f = e.target, b = e.submitter || f.querySelector("button[type=submit], button:not([type])");
    if (f.dataset.confirm && !confirm(f.dataset.confirm)) { e.preventDefault(); return; }
    if (f.dataset.sent) { e.preventDefault(); return; }
    f.dataset.sent = "1";
    if (b && !b.classList.contains("tick")) { b.style.width = b.offsetWidth + "px"; b.classList.add("busy"); }
    if (b && b.classList.contains("tick")) b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") === "true" ? "false" : "true");
    if (navigator.vibrate) try { navigator.vibrate(8); } catch (x) {}
  });
  // Back to a page from the browser's history: its forms can be sent again.
  window.addEventListener("pageshow", function () { $$("form[data-sent]").forEach(function (f) { delete f.dataset.sent; }); $$("button.busy").forEach(function (b) { b.classList.remove("busy"); b.style.width = ""; }); });

  // Things arrive one after another.
  $$("[data-stagger]").forEach(function (p) { Array.prototype.forEach.call(p.children, function (c, i) { c.style.setProperty("--i", Math.min(i, 12)); }); });

  // "3 minutes ago", kept true while the page is open: <time datetime="..." data-ago>.
  var rtf = window.Intl && Intl.RelativeTimeFormat ? new Intl.RelativeTimeFormat(undefined, { numeric: "auto" }) : null;
  function ago() {
    if (!rtf) return;
    $$("time[data-ago]").forEach(function (t) {
      var s = (new Date(t.getAttribute("datetime")) - Date.now()) / 1000, a = Math.abs(s);
      var u = a < 60 ? ["second", s] : a < 3600 ? ["minute", s / 60] : a < 86400 ? ["hour", s / 3600] : a < 2592000 ? ["day", s / 86400] : a < 31536000 ? ["month", s / 2592000] : ["year", s / 31536000];
      t.textContent = rtf.format(Math.round(u[1]), u[0]);
    });
  }
  ago(); setInterval(ago, 30000);

  // Numbers count up to their value: <b data-count>42</b>.
  $$("[data-count]").forEach(function (el) {
    var end = parseFloat(el.textContent.replace(/[^0-9.\-]/g, "")); if (!isFinite(end) || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var text = el.textContent, dec = (text.split(".")[1] || "").replace(/\D/g, "").length, t0 = null;
    function step(t) { t0 = t0 || t; var p = Math.min(1, (t - t0) / 700), v = end * (1 - Math.pow(1 - p, 3));
      el.textContent = text.replace(/-?[0-9][0-9,]*(\.[0-9]+)?/, v.toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec }));
      if (p < 1) requestAnimationFrame(step); }
    requestAnimationFrame(step);
  });

  // Sheets: <button data-open="id"> opens <dialog class="sheet" id="id">; a tap outside closes it.
  document.addEventListener("click", function (e) {
    var o = e.target.closest("[data-open]"); if (o) { var d = document.getElementById(o.dataset.open); if (d && d.showModal) { d.showModal(); var i = d.querySelector("input,textarea,select"); if (i) i.focus(); } return; }
    if (e.target.matches("dialog.sheet")) e.target.close();
    var c = e.target.closest("[data-close]"); if (c) { var dd = c.closest("dialog"); if (dd) dd.close(); return; }
    var cp = e.target.closest("[data-copy]"); if (cp) { navigator.clipboard.writeText(cp.dataset.copy).then(function () { toast("Copied"); }); return; }
    var sh = e.target.closest("[data-share]"); if (sh) { var u = sh.dataset.share || location.href;
      if (navigator.share) navigator.share({ title: document.title, url: u }).catch(function () {}); else navigator.clipboard.writeText(u).then(function () { toast("Link copied"); }); }
  });

  // Live search over a list: <input data-filter="#list"> hides rows whose words do not match.
  $$("input[data-filter]").forEach(function (inp) {
    var list = document.querySelector(inp.dataset.filter); if (!list) return;
    var none = list.parentNode.querySelector("[data-filter-none]");
    inp.addEventListener("input", function () {
      var q = inp.value.trim().toLowerCase(), shown = 0;
      Array.prototype.forEach.call(list.children, function (r) { var hit = !q || r.textContent.toLowerCase().indexOf(q) > -1; r.hidden = !hit; shown += hit; });
      if (none) none.hidden = shown > 0;
    });
  });

  // The row just added or changed is shown: redirect to a URL ending #item-<id> and give the row that id.
  if (location.hash.indexOf("#item-") === 0) { var f = document.getElementById(location.hash.slice(1)); if (f) { f.classList.add("fresh"); f.scrollIntoView({ block: "center" }); } }

  // The header gets a line under it once the page scrolls.
  var top = document.querySelector(".top");
  if (top) addEventListener("scroll", function () { top.style.borderBottomColor = scrollY > 4 ? "var(--line)" : "transparent"; }, { passive: true });
})();
