/* Credwise website: phone menu and the public EMI calculator.
   The EMI maths is the same reducing-balance formula as core/loans.py and the app. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var fmt = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  function inr(n) { return "₹" + fmt.format(Math.round(Number(n) || 0)); }
  function short(n) {
    if (n >= 10000000) return "₹" + Math.round(n / 100000) / 100 + " Cr";
    if (n >= 100000) return "₹" + Math.round(n / 1000) / 100 + "L";
    return inr(n);
  }

  // ---- phone menu
  var menu = $("menu-btn"), links = $("links");
  if (menu && links) {
    menu.addEventListener("click", function () {
      var open = links.classList.toggle("open");
      menu.setAttribute("aria-expanded", String(open));
    });
    links.addEventListener("click", function (e) {
      if (e.target.tagName === "A") { links.classList.remove("open"); menu.setAttribute("aria-expanded", "false"); }
    });
  }

  // ---- bank logos in the moving strip (initials stay if a logo fails)
  document.querySelectorAll(".bank-chip").forEach(function (chip) {
    var url = window.lenderLogo && window.lenderLogo(chip.dataset.name);
    var box = chip.querySelector(".bank-logo");
    box.textContent = window.lenderInitials ? window.lenderInitials(chip.dataset.name) : box.textContent;
    if (!url) return;
    var img = new Image(); img.alt = ""; img.decoding = "async";
    img.onload = function () { box.textContent = ""; box.classList.add("has-logo"); box.appendChild(img); };
    img.src = url;
  });

  // ---- EMI calculator
  if (!$("amt")) return;
  var KINDS = {
    home:     { min: 100000, max: 50000000, step: 100000, amt: 3000000, rate: 8.5, yrs: 20, maxYrs: 30 },
    personal: { min: 50000,  max: 5000000,  step: 10000,  amt: 500000,  rate: 11,  yrs: 5,  maxYrs: 7 },
    car:      { min: 100000, max: 10000000, step: 50000,  amt: 800000,  rate: 9,   yrs: 5,  maxYrs: 8 }
  };
  var s = { kind: "personal", amt: 0, rate: 0, months: 0, years: true };

  function emi(p, rate, n) {
    var r = rate / 1200;
    if (p <= 0 || n <= 0) return 0;
    if (!r) return p / n;
    var f = Math.pow(1 + r, n);
    return p * r * f / (f - 1);
  }
  function setKind(kind) {
    var k = KINDS[kind]; s.kind = kind;
    document.querySelectorAll("[data-kind]").forEach(function (b) {
      var on = b.dataset.kind === kind; b.classList.toggle("on", on); b.setAttribute("aria-selected", String(on));
    });
    var a = $("amt"); a.min = k.min; a.max = k.max; a.step = k.step;
    $("amt-lo").textContent = short(k.min); $("amt-hi").textContent = short(k.max);
    s.amt = k.amt; s.rate = k.rate; s.months = k.yrs * 12;
    tenRange(); paint(true);
  }
  function tenRange() {
    var k = KINDS[s.kind], t = $("ten");
    $("yr").classList.toggle("on", s.years); $("mo").classList.toggle("on", !s.years);
    if (s.years) { t.min = 1; t.max = k.maxYrs; $("ten-lo").textContent = "1 yr"; $("ten-hi").textContent = k.maxYrs + " yrs"; }
    else { t.min = 6; t.max = k.maxYrs * 12; $("ten-lo").textContent = "6 mo"; $("ten-hi").textContent = k.maxYrs * 12 + " mo"; }
    t.step = 1;
  }
  function paint(boxes) {
    var k = KINDS[s.kind], p = s.amt, n = s.months, rate = s.rate;
    $("amt").value = Math.min(k.max, Math.max(k.min, p));
    $("rate").value = rate;
    $("ten").value = s.years ? Math.round(n / 12) : n;
    if (boxes) {
      $("amt-in").value = p ? fmt.format(p) : "";
      $("rate-in").value = rate ? String(rate) : "";
      $("ten-in").value = s.years ? String(Math.round(n / 12 * 10) / 10) : String(n);
    }
    var e = emi(p, rate, n), total = e * n, interest = Math.max(0, total - p);
    $("out").textContent = e ? inr(e) : "—";
    $("o-p").textContent = inr(p); $("o-i").textContent = inr(interest); $("o-t").textContent = inr(total);
    var share = total ? Math.round(1000 * p / total) / 10 : 0;
    $("arc").setAttribute("stroke-dasharray", share + " " + (100 - share));
    $("calc-go").href = "/app?signup=1&emi=" + encodeURIComponent(s.kind + ":" + Math.round(p));

    var body = $("sched"); body.textContent = "";
    var bal = p, r = rate / 1200;
    for (var y = 1, m = 0; m < n; y++) {
      var pp = 0, ii = 0;
      for (var j = 0; j < 12 && m < n; j++, m++) {
        var it = bal * r, pr = Math.min(bal, e - it);
        ii += it; pp += pr; bal = Math.max(0, bal - pr);
      }
      var tr = document.createElement("tr");
      [String(y), inr(pp), inr(ii), inr(bal)].forEach(function (t) {
        var td = document.createElement("td"); td.textContent = t; tr.appendChild(td);
      });
      body.appendChild(tr);
    }
  }
  function num(v) { return parseFloat(String(v).replace(/[^\d.]/g, "")) || 0; }

  document.querySelectorAll("[data-kind]").forEach(function (b) {
    b.addEventListener("click", function () { setKind(b.dataset.kind); });
  });
  $("amt").addEventListener("input", function () { s.amt = Number(this.value); paint(true); });
  $("rate").addEventListener("input", function () { s.rate = Number(this.value); paint(true); });
  $("ten").addEventListener("input", function () { s.months = s.years ? Number(this.value) * 12 : Number(this.value); paint(true); });
  $("amt-in").addEventListener("input", function () {
    var v = Math.round(num(this.value)); this.value = v ? fmt.format(v) : "";
    s.amt = Math.min(v, 100000000); paint(false);
  });
  $("rate-in").addEventListener("input", function () { s.rate = Math.min(num(this.value), 60); paint(false); });
  $("ten-in").addEventListener("input", function () {
    var v = num(this.value); s.months = Math.min(600, Math.round(s.years ? v * 12 : v)); paint(false);
  });
  ["amt-in", "rate-in", "ten-in"].forEach(function (id) { $(id).addEventListener("blur", function () { paint(true); }); });
  $("yr").addEventListener("click", function () { s.years = true; s.months = Math.max(12, Math.round(s.months / 12) * 12); tenRange(); paint(true); });
  $("mo").addEventListener("click", function () { s.years = false; tenRange(); paint(true); });

  setKind("personal");
})();
