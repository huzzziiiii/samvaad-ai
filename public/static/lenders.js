/* Bank and NBFC logos, shared by the app (/app) and the website (/).
   Each lender has ONE logo address that was checked by eye on 7 Dec 2026.
   Logo services can't be trusted to pick a domain on their own: for a domain
   they don't know they return a grey placeholder that looks like a real icon
   (that is how Axis Bank ended up with a grey arrow). If a logo breaks,
   the initials show instead.
   Match: the longest name fragment that appears in the lender's name wins. */
(function () {
  var S2 = "https://www.google.com/s2/favicons?sz=128&domain=";
  var V2 = "https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&size=128&url=https://";
  var LOGOS = [
    ["state bank of india", S2 + "onlinesbi.sbi"], ["sbi card", V2 + "www.sbicard.com"], ["sbi", S2 + "onlinesbi.sbi"],
    ["union bank of india", V2 + "www.unionbankofindia.co.in"],
    ["punjab national", V2 + "www.pnbindia.in"], ["pnb", V2 + "www.pnbindia.in"],
    ["bank of baroda", S2 + "bankofbaroda.in"], ["bank of india", S2 + "bankofindia.bank.in"],
    ["canara", S2 + "canarabank.com"], ["federal bank", V2 + "federalbank.co.in"],
    ["hdb financial", S2 + "hdbfs.com"], ["hdfc", S2 + "hdfcbank.com"], ["icici", S2 + "icicibank.com"],
    ["idbi", S2 + "idbibank.in"], ["idfc", S2 + "idfcfirstbank.com"], ["indusind", S2 + "indusind.com"],
    ["kotak", S2 + "kotak.com"], ["axis", S2 + "axisbank.com"], ["yes bank", S2 + "yesbank.in"],
    ["rbl", V2 + "www.rblbank.com"], ["indian bank", V2 + "www.indianbank.in"], ["indian overseas", V2 + "www.iob.in"],
    ["central bank of india", V2 + "www.centralbankofindia.co.in"], ["au small finance", V2 + "www.aubank.in"],
    ["bandhan", V2 + "www.bandhanbank.com"], ["standard chartered", V2 + "www.sc.com"], ["hsbc", V2 + "www.hsbc.co.in"],
    ["dbs", V2 + "www.dbs.com"], ["aditya birla", S2 + "adityabirlacapital.com"], ["bajaj", S2 + "bajajfinserv.in"],
    ["l&t", S2 + "ltfs.com"], ["lic housing", S2 + "lichousing.com"], ["manappuram", S2 + "manappuram.com"],
    ["muthoot", S2 + "muthootfinance.com"], ["piramal", S2 + "piramalfinance.com"], ["poonawalla", S2 + "poonawallafincorp.com"],
    ["tata capital", S2 + "tatacapital.com"], ["shriram", V2 + "www.shriramfinance.in"], ["cholamandalam", V2 + "www.cholamandalam.com"],
    ["mahindra finance", V2 + "www.mahindrafinance.com"], ["fullerton", V2 + "www.smfgindiacredit.com"], ["smfg", V2 + "www.smfgindiacredit.com"],
    ["incred", V2 + "www.incred.com"], ["hero fincorp", V2 + "www.herofincorp.com"]
  ];
  window.lenderLogo = function (name) {
    var n = (name || "").toLowerCase(), best = null;
    LOGOS.forEach(function (p) { if (n.indexOf(p[0]) !== -1 && (!best || p[0].length > best[0].length)) best = p; });
    return best ? best[1] : null;
  };
  window.lenderInitials = function (name) {
    return (name || "?").replace(/\b(Bank|of|India|Finance|Financial|Services|Capital|Ltd|Limited)\b/gi, "").trim()
      .split(/\s+/).slice(0, 2).map(function (w) { return w[0]; }).join("").toUpperCase() || (name || "?")[0];
  };
})();
