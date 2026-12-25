"""The Samvaad customer app: sign-in, loans, plans, savings, Ask Ritu, requests."""
import base64
import os
import tempfile

from flask import Blueprint, render_template, request, jsonify, redirect, url_for, make_response

from core import auth
from core import loans as L
from core import advisor
from core import limits
from core.store import get_store, REQUEST_KINDS, now as store_now

bp = Blueprint("customer", __name__)


def store_or_error():
    s = get_store()
    if s is None:
        return None, (jsonify({"error": "The database isn't set up yet. Add SUPABASE_URL and SUPABASE_SERVICE_KEY."}), 503)
    return s, None


def user_id():
    return auth.current_user()["id"]


def load_loans(store, uid):
    """Loans from the database, normalised for the maths engine."""
    out = []
    for row in store.list_loans(uid):
        try:
            loan = L.clean_loan(row)
        except ValueError:
            continue
        loan["id"] = row["id"]
        out.append(loan)
    return out


def offers(store):
    return store.list_banks(active_only=True)


def log(store, kind, summary="", details=None, uid=None):
    """Record what the customer did, for the admin activity feed. Never breaks the request."""
    if auth.is_admin():
        return
    try:
        store.log_event(uid or user_id(), kind, summary, details)
    except Exception:
        pass


def loan_line(l):
    return f"{L.LOAN_TYPES.get(l.get('type'), 'Loan')} · {l.get('lender') or 'lender not given'} · {L.inr(l.get('outstanding') or 0)} at {advisor.pct(l.get('rate') or 0)}"


# ------------------------------------------------------------------ pages

@bp.route("/login")
def login():
    """Sign-in happens inside the app."""
    return redirect(url_for("customer.app_home"))


def _asset_version():
    """Changes on every deploy, so phones load the new app files."""
    sha = os.getenv("VERCEL_GIT_COMMIT_SHA")
    if sha:
        return sha[:8]
    from flask import current_app
    try:
        return str(int(max(os.path.getmtime(os.path.join(current_app.static_folder, "m", f)) for f in ("app.js", "app.css"))))
    except OSError:
        return "1"


@bp.route("/")
def website():
    """The public Credwise website. Same look as the app; Sign in opens the app
    with the same account."""
    from datetime import date
    user = auth.current_user()
    resp = make_response(render_template(
        "site.html", v=_asset_version(), user=user, legal=legal_info(),
        partners=partner_names(get_store()), year=date.today().year,
        play_url=os.getenv("PLAY_STORE_URL", "").strip() or None))
    resp.headers["Cache-Control"] = "public, max-age=0, must-revalidate" if not user else "no-store"
    return resp


@bp.route("/app")
def app_home():
    """The Samvaad app (phone-style). It handles its own sign-in."""
    cfg = auth.public_config()
    user = auth.current_user()
    cfg.update(user={"email": user.get("email"), "name": user.get("name")} if user else None,
               support_phone="".join(ch for ch in os.getenv("SUPPORT_PHONE", "") if ch.isdigit()) or None)
    resp = make_response(render_template("mobile.html", cfg=cfg, v=_asset_version()))
    resp.headers["Cache-Control"] = "no-store"
    return resp


def legal_info():
    """Contact details shown on the privacy page and in the app. Set these in
    Vercel's environment variables so Credwise can change them without code."""
    digits = lambda v: "".join(ch for ch in (v or "") if ch.isdigit())
    support_phone = digits(os.getenv("SUPPORT_PHONE"))
    return {
        "company": os.getenv("COMPANY_NAME", "Credwise"),
        "address": os.getenv("COMPANY_ADDRESS", ""),
        "support_email": os.getenv("SUPPORT_EMAIL", ""),
        "support_phone": support_phone,
        # Grievance officer's name and phone are hidden until Credwise appoints one;
        # to show them again: os.getenv("GRIEVANCE_NAME") / digits(os.getenv("GRIEVANCE_PHONE")).
        "grievance_name": "",
        "grievance_email": os.getenv("GRIEVANCE_EMAIL", "") or os.getenv("SUPPORT_EMAIL", ""),
        "grievance_phone": "",
    }


def phone_display(d):
    return f"+{d[:2]} {d[2:7]} {d[7:]}" if d and len(d) == 12 else (f"+{d}" if d else "")


bp.add_app_template_filter(phone_display, "phone")


def partner_names(store):
    """Banks and NBFCs Credwise works with: active lenders with a personal, business or home loan offer."""
    try:
        # placeholder offers from the starter schema ("Sample Bank A") are never shown publicly
        names = {b["name"].strip() for b in store.list_banks(active_only=True)
                 if b.get("name") and "sample" not in b["name"].lower()
                 and b.get("product") in L.OFFERED_TYPES}
    except Exception:
        names = set()
    return sorted(names, key=str.lower)


@bp.route("/privacy")
def privacy():
    store = get_store()
    from datetime import date
    return render_template("privacy.html", active="privacy", legal=legal_info(), partners=partner_names(store),
                           v=_asset_version(), user=auth.current_user(), year=date.today().year)


@bp.route("/delete-account")
def delete_account_page():
    """Public page Google Play asks for: how to delete your account and data."""
    return render_template("delete_account.html", legal=legal_info())


@bp.route("/api/legal")
def legal_api():
    store = get_store()
    return jsonify({"legal": legal_info(), "partners": partner_names(store)})


# The service worker is kept in code: on Vercel, files in public/ are served by
# the CDN and the Python function can't read them. It must live at /sw.js (not
# /static/...) so it can look after the whole app.
SERVICE_WORKER = r"""// Credwise service worker: lets the app install on phones and open its shell
// offline. Pages and API calls always go to the network first, so customers
// never see stale loan numbers.
var CACHE = "credwise-v4";
var SHELL = ["/static/m/app.css", "/static/m/app.js", "/static/m/admin.js", "/static/m/icons/icon-192.png"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) { return c.addAll(SHELL); }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (e) {
  var url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.indexOf("/static/") === 0) {
    // static files: cache first, refresh in the background
    e.respondWith(caches.open(CACHE).then(function (c) {
      return c.match(e.request).then(function (hit) {
        var net = fetch(e.request).then(function (res) { if (res.ok) c.put(e.request, res.clone()); return res; });
        return hit || net;
      });
    }));
  }
  // everything else (pages, /api, /auth) goes straight to the network
});
"""


@bp.route("/manifest.webmanifest")
def manifest():
    return redirect("/static/manifest.webmanifest", code=301)


@bp.route("/sw.js")
def service_worker():
    resp = make_response(SERVICE_WORKER)
    resp.headers["Content-Type"] = "application/javascript"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/auth/config")
def auth_config():
    return jsonify(auth.public_config())


@bp.route("/auth/session", methods=["POST"])
def auth_session():
    payload = request.get_json(silent=True) or {}
    # Generous per-IP cap: Jio/Airtel and office Wi-Fi put many people behind one IP.
    # Passwords and SMS codes are checked by Supabase (with its own limits), not here.
    if limits.too_fast("auth:" + limits.client_ip(request), 200, 600):
        return jsonify({"error": "Too many sign-in attempts. Wait a few minutes and try again."}), 429
    m = auth.mode()
    if m == "off":
        return jsonify({"error": "Sign-in isn't set up on this server yet."}), 503
    if auth.ON_VERCEL and not os.getenv("SECRET_KEY"):
        return jsonify({"error": "SECRET_KEY isn't set on the server, so sign-in can't stay secure."}), 503

    if m == "supabase":
        user = auth.verify_supabase_token(payload.get("access_token"))
        if not user:
            return jsonify({"error": "That sign-in has expired. Please sign in again."}), 401
    else:  # local test mode: any email, or a phone with the test code 123456
        from core import sms
        email = (payload.get("email") or "").strip().lower()
        mobile = sms.indian_mobile(payload.get("phone"))
        if mobile:
            if str(payload.get("code") or "") != "123456":
                return jsonify({"error": "That code isn't right. Check the SMS and try again."}), 400
            user = {"id": auth.local_user_id("+" + mobile), "email": "", "phone": "+" + mobile, "name": ""}
        elif "@" not in email or len(email) > 120:
            return jsonify({"error": "Enter a valid email address."}), 400
        else:
            user = {"id": auth.local_user_id(email), "email": email, "name": (payload.get("name") or "").strip()[:60]}

    store, err = store_or_error()
    if err:
        return err
    existing = store.get_profile(user["id"])
    fields = {}
    if user.get("email"):
        fields["email"] = user["email"]
    if user.get("phone") and not (existing or {}).get("phone"):
        fields["phone"] = user["phone"]   # signed in with this number, so it's verified
    if user.get("name") and not (existing or {}).get("name"):
        fields["name"] = user["name"]
    store.upsert_profile(user["id"], fields)
    auth.sign_in(user)
    if not auth.is_admin(user):
        log(store, "signed_in" if existing else "signed_up", user.get("email") or user.get("phone") or "", uid=user["id"])
    nxt = payload.get("next") or ""
    return jsonify({"ok": True, "next": nxt if nxt.startswith("/") and not nxt.startswith("//") else "/app"})


@bp.route("/api/hooks/send-sms", methods=["POST"])
def send_sms_hook():
    """Supabase calls this with each login code; we deliver it by SMS through MSG91."""
    from core import sms
    body = request.get_data()
    try:
        sms.verify_hook(body, request.headers)
    except sms.SmsError as exc:
        print("[sms hook] rejected:", exc)
        return jsonify({"error": {"http_code": 401, "message": "Not allowed."}}), 401
    data = request.get_json(silent=True) or {}
    phone = ((data.get("user") or {}).get("phone")) or ""
    otp = (data.get("sms") or {}).get("otp")
    if limits.too_fast("sms:" + phone, 5, 3600):
        return jsonify({"error": {"http_code": 429, "message": "Too many codes for this number. Try again in an hour."}}), 429
    try:
        sms.send_otp(phone, otp)
    except sms.SmsError as exc:
        print("[sms hook] send failed:", exc)
        return jsonify({"error": {"http_code": 500, "message": "Couldn't send the code. Try again in a minute."}}), 500
    return jsonify({})


@bp.route("/auth/logout", methods=["POST"])
def auth_logout():
    auth.sign_out()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- profile

@bp.route("/api/me")
@auth.login_required
def me():
    store, err = store_or_error()
    if err:
        return err
    return jsonify({
        "user": auth.current_user(),
        "profile": store.get_profile(user_id()) or {},
        "is_admin": auth.is_admin(),
        "ai": advisor.provider_label(),
        "voice": bool(os.getenv("SARVAM_API_KEY")),
        "loan_types": L.LOAN_TYPES,
        "default_foreclosure": L.DEFAULT_FORECLOSURE_PCT,
    })


@bp.route("/api/me", methods=["DELETE"])
@auth.login_required
def delete_me():
    """Customer deletes their account and every piece of data we hold."""
    store, err = store_or_error()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if data.get("confirm") != "DELETE":
        return jsonify({"error": "Type DELETE to confirm."}), 400
    uid = user_id()
    report_path = (store.get_profile(uid) or {}).get("cibil_report")
    if report_path:
        try:
            store.delete_report(report_path)
        except Exception:
            pass  # the nightly cleanup will catch a leftover file
    try:
        store.delete_user(uid)
    except Exception:
        return jsonify({"error": "Couldn't delete everything just now. Try again, or call us and we'll do it."}), 502
    auth.sign_out()
    return jsonify({"deleted": True})


@bp.route("/api/me", methods=["PUT"])
@auth.login_required
def update_me():
    store, err = store_or_error()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if data.get("consent") is True:
        log(store, "consent", "Agreed to the privacy policy and to Credwise contacting them",
            {"policy": "privacy-2026-11", "ip": request.headers.get("x-forwarded-for", request.remote_addr)})
    clean = {}
    for key in ("name", "phone", "employer", "city"):
        if key in data:
            clean[key] = str(data[key] or "").strip()[:80]
    if "salary" in data:
        raw = str(data["salary"] or "").replace(",", "").replace("₹", "").strip()
        if raw:
            try:
                salary = float(raw)
            except ValueError:
                return jsonify({"error": "Salary must be a number, like 75000."}), 400
            if salary <= 0 or salary > 10_000_000:
                return jsonify({"error": "Enter your monthly take-home salary in rupees."}), 400
            clean["salary"] = round(salary, 0)
        else:
            clean["salary"] = None
    if "age" in data:
        raw = str(data["age"] or "").strip()
        if raw:
            if not raw.isdigit() or not 18 <= int(raw) <= 75:
                return jsonify({"error": "Enter your age in years, between 18 and 75."}), 400
            clean["age"] = int(raw)
        else:
            clean["age"] = None
    if clean.get("phone"):
        digits = "".join(ch for ch in clean["phone"] if ch.isdigit())[-10:]
        if len(digits) != 10 or digits[0] not in "6789":
            return jsonify({"error": "Enter a valid 10-digit mobile number."}), 400
        clean["phone"] = digits
    before = store.get_profile(user_id()) or {}
    profile = store.upsert_profile(user_id(), clean)
    changed = [k for k in clean if (before.get(k) or None) != (clean[k] or None)]
    if changed:
        labels = {"name": "name", "phone": "phone", "employer": "company", "city": "city", "salary": "salary", "age": "age"}
        log(store, "details", "Changed " + ", ".join(labels.get(k, k) for k in changed),
            {k: clean[k] for k in changed})
    return jsonify({"profile": profile})


# ------------------------------------------------------------------ loans

def _loans_payload(store, uid):
    profile = store.get_profile(uid) or {}
    loans = load_loans(store, uid)
    return {"loans": loans, "overview": L.overview(loans, profile.get("salary")), "profile": profile}


@bp.route("/api/loans")
@auth.login_required
def list_loans():
    store, err = store_or_error()
    if err:
        return err
    return jsonify(_loans_payload(store, user_id()))


@bp.route("/api/loans", methods=["POST"])
@auth.login_required
def add_loan():
    store, err = store_or_error()
    if err:
        return err
    if len(store.list_loans(user_id())) >= 25:
        return jsonify({"error": "You can add up to 25 loans."}), 400
    try:
        loan = L.clean_loan(request.get_json(silent=True) or {})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.add_loan(user_id(), loan)
    log(store, "loan_added", loan_line(loan), {"loan": loan})
    return jsonify(_loans_payload(store, user_id()))


@bp.route("/api/loans/bulk", methods=["POST"])
@auth.login_required
def add_loans_bulk():
    """Loans read from a CIBIL report, checked by the customer."""
    store, err = store_or_error()
    if err:
        return err
    items = (request.get_json(silent=True) or {}).get("loans") or []
    if not isinstance(items, list) or not items:
        return jsonify({"error": "No loans to add."}), 400
    if len(store.list_loans(user_id())) + len(items) > 25:
        return jsonify({"error": "You can add up to 25 loans."}), 400
    cleaned = []
    for i, raw in enumerate(items[:25]):
        try:
            cleaned.append(L.clean_loan({**raw, "source": "cibil"}))
        except ValueError as exc:
            name = L.LOAN_TYPES.get(raw.get("type"), "Loan")
            return jsonify({"error": f"{name} ({raw.get('lender') or 'no lender'}): {exc}", "index": i}), 400
    for loan in cleaned:
        store.add_loan(user_id(), loan)
    # Tell the Credwise team which numbers the app estimated, so they confirm them with the customer.
    estimated = [[k for k in ("rate", "emi") if raw.get(k + "_estimated") is True] for raw in items[:25]]
    n_est = sum(1 for e in estimated if e)
    log(store, "loan_added", f"{len(cleaned)} loan{'s' if len(cleaned) != 1 else ''} from CIBIL report" +
        (f" ({n_est} with estimated rate or EMI)" if n_est else "") + ": " +
        "; ".join(loan_line(l) for l in cleaned)[:280], {"loans": cleaned, "source": "cibil", "estimated": estimated})
    return jsonify(_loans_payload(store, user_id()))


@bp.route("/api/loans/<loan_id>", methods=["PUT"])
@auth.login_required
def edit_loan(loan_id):
    store, err = store_or_error()
    if err:
        return err
    try:
        loan = L.clean_loan(request.get_json(silent=True) or {})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.update_loan(user_id(), loan_id, loan)
    log(store, "loan_updated", loan_line(loan), {"loan": loan})
    return jsonify(_loans_payload(store, user_id()))


@bp.route("/api/loans/<loan_id>", methods=["DELETE"])
@auth.login_required
def remove_loan(loan_id):
    store, err = store_or_error()
    if err:
        return err
    gone = next((l for l in store.list_loans(user_id()) if l["id"] == loan_id), None)
    store.delete_loan(user_id(), loan_id)
    if gone:
        log(store, "loan_removed", loan_line(gone), {"loan": gone})
    return jsonify(_loans_payload(store, user_id()))


# ------------------------------------------------------- plans & savings

@bp.route("/api/plan")
@auth.login_required
def plan():
    store, err = store_or_error()
    if err:
        return err
    loans = load_loans(store, user_id())
    try:
        extra = max(0.0, min(10_000_000.0, float(request.args.get("extra") or 0)))
    except ValueError:
        extra = 0.0
    strategy = "snowball" if request.args.get("strategy") == "snowball" else "avalanche"
    return jsonify({"plan": L.payoff_plan(loans, extra, strategy), "loans": loans})


@bp.route("/api/savings")
@auth.login_required
def savings():
    store, err = store_or_error()
    if err:
        return err
    uid = user_id()
    loans = load_loans(store, uid)
    profile = store.get_profile(uid) or {}
    bank_offers = offers(store)
    new_type = request.args.get("type") or "personal"
    if new_type not in L.OFFERED_TYPES:
        new_type = "personal"
    return jsonify({
        "transfers": L.savings_finder(loans, bank_offers),
        "eligibility": L.eligibility(profile.get("salary"), loans, bank_offers, new_type, cibil_score=profile.get("cibil_score")),
        "salary": profile.get("salary"),
        "fresh_types": sorted({o["product"] for o in bank_offers} & set(L.OFFERED_TYPES)),
    })


# --------------------------------------------------------------- requests

@bp.route("/api/requests")
@auth.login_required
def my_requests():
    store, err = store_or_error()
    if err:
        return err
    return jsonify({"requests": store.list_requests(user_id()), "kinds": REQUEST_KINDS})


@bp.route("/api/requests", methods=["POST"])
@auth.login_required
def new_request():
    """'Get this done'. The server re-calculates what the customer saw, so the
    request you receive is based on the app's numbers, not the browser's."""
    store, err = store_or_error()
    if err:
        return err
    uid = user_id()
    data = request.get_json(silent=True) or {}
    kind = data.get("kind")
    if kind not in REQUEST_KINDS:
        return jsonify({"error": "Unknown request type."}), 400
    phone = "".join(ch for ch in str(data.get("phone") or "") if ch.isdigit() or ch == "+")
    if len(phone.lstrip("+")) < 10:
        return jsonify({"error": "Add a phone number so the Credwise team can call you."}), 400
    mine = store.list_requests(uid)
    if kind == "loan_review":
        open_one = next((r for r in mine if r.get("kind") == "loan_review" and r.get("status") in ("new", "contacted", "in_progress")), None)
        if open_one:  # already with the team; don't create duplicates on every Proceed
            return jsonify({"ok": True, "id": open_one["id"], "existing": True})
    if len(mine) >= 50:
        return jsonify({"error": "You have too many open requests. The team will get back to you."}), 429
    if limits.over_daily(store, uid, "request"):
        return jsonify({"error": limits.MESSAGES["request"]}), 429

    store.upsert_profile(uid, {"phone": phone})
    profile = store.get_profile(uid) or {}
    loans = load_loans(store, uid)
    bank_offers = offers(store)
    details = {
        "note": str(data.get("note") or "").strip()[:500],
        "loans": loans,
        "overview": {k: v for k, v in L.overview(loans, profile.get("salary")).items() if k != "loans"},
        "salary": profile.get("salary"),
    }
    if kind == "balance_transfer":
        loan = next((l for l in loans if l["id"] == data.get("loan_id")), None)
        if not loan:
            return jsonify({"error": "Pick the loan you want to move."}), 400
        options = L.transfer_options(loan, bank_offers)
        chosen = next((o for o in options if o["bank_id"] == data.get("bank_id")), options[0] if options else None)
        details.update(loan=loan, offer=chosen)
        if data.get("bank_id"):  # from "Best banks for you": every loan this bank can take
            plan = next((b for b in L.best_banks(loans, bank_offers, profile) if b["bank_id"] == data.get("bank_id")), None)
            if plan:
                details.update(bank_plan=plan)
                # the figures the customer saw: their likely rate, not the bank's best case
                mine = next((x for x in plan["loans"] if x["loan_id"] == loan["id"]), plan["loans"][0])
                case = {"rate": mine["new_rate"], "new_emi": mine["new_emi"],
                        "emi_change": mine["new_emi"] - mine["old_emi"], "net_saving": mine["net_saving"]}
                details.update(offer={"bank": plan["bank"], "bank_id": mine["offer_id"], "tenure_months": mine["tenure_months"],
                                      "processing_fee": mine["fees"], "foreclosure_charge": 0,
                                      "best": case, "cautious": case})
    elif kind == "fresh_loan":
        loan_type = data.get("loan_type") if data.get("loan_type") in L.OFFERED_TYPES else "personal"
        elig = L.eligibility(profile.get("salary"), loans, bank_offers, loan_type, cibil_score=profile.get("cibil_score"))
        details.update(loan_type=loan_type, amount_wanted=data.get("amount"), eligibility=elig)
        bank = next((o for o in (elig or {}).get("offers", []) if o["bank_id"] == data.get("bank_id")), None)
        if bank:  # the bank the customer picked on the fresh-loan screen
            details.update(offer={**bank, "emi": data.get("emi"), "foir_after": data.get("foir_after")})
    elif kind == "payoff_help":
        details.update(plan=L.payoff_plan(loans, float(data.get("extra") or 0)))
    elif kind == "consolidation":
        ids = set(data.get("loan_ids") or [])
        result = L.consolidation([l for l in loans if l["id"] in ids], bank_offers, profile, loans)
        if not result["options"]:
            return jsonify({"error": result["reason"] or "Pick the loans you want to merge."}), 400
        chosen = next((o for o in result["options"] if o["bank_id"] == data.get("bank_id")), result["options"][0])
        details.update(consolidation={k: v for k, v in result.items() if k != "options"}, offer=chosen)
    if kind == "loan_review":
        if not loans:
            return jsonify({"error": "Add your loans first."}), 400
        details.update(best_banks=[{k: b.get(k) for k in ("bank", "best_rate", "emi_now", "emi_new", "emi_saving", "net_saving")}
                                   for b in L.best_banks(loans, bank_offers, profile)[:3]],
                       cibil_score=profile.get("cibil_score"))
    if kind == "callback":
        details.update(call_time=str(data.get("call_time") or "")[:60], topic=str(data.get("topic") or "")[:60])
    req_id = store.create_request(uid, kind, details)
    what = {"balance_transfer": lambda: f"{L.LOAN_TYPES.get(details['loan']['type'])} → {(details.get('offer') or {}).get('bank', 'best offer')}",
            "fresh_loan": lambda: f"{L.LOAN_TYPES.get(details['loan_type'])}, {details.get('amount_wanted') or 'amount not given'}",
            "payoff_help": lambda: f"Extra {L.inr(float(data.get('extra') or 0))} a month",
            "loan_review": lambda: f"{len(loans)} loans, {L.inr(details['overview'].get('total_outstanding') or 0)}"
                                   + (f" · best saving {L.inr(details['best_banks'][0]['net_saving'])} with {details['best_banks'][0]['bank']}" if details.get('best_banks') else ""),
            "callback": lambda: f"{details.get('call_time') or 'any time'} · {details.get('topic') or ''}".strip(" ·"),
            "consolidation": lambda: f"{len(details['consolidation']['loans'])} loans ({L.inr(details['consolidation']['principal'])}) → {details['offer']['bank']} at {details['offer']['rate']}%"}
    try:
        line = what[kind]()
    except Exception:
        line = ""
    log(store, "request", f"{REQUEST_KINDS[kind]}: {line} · phone {phone}", {"request_id": req_id, "kind": kind})
    return jsonify({"ok": True, "id": req_id})


# --------------------------------------------------------------- Ask Ritu

@bp.route("/api/ritu", methods=["POST"])
@auth.login_required
def ask_ritu():
    store, err = store_or_error()
    if err:
        return err
    uid = user_id()
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:1000]
    if not message:
        return jsonify({"error": "Type or say your question first."}), 400
    if limits.over_daily(store, uid, "ritu"):
        return jsonify({"error": limits.MESSAGES["ritu"]}), 429
    if limits.too_fast("ritu:" + uid, 6, 60):
        return jsonify({"error": "Slow down a little. Ask again in a minute."}), 429
    voice = bool(data.get("voice"))
    log(store, "ritu", message[:300], {"voice": voice})
    try:
        reply, used = advisor.ask(message, data.get("history") or [], store.get_profile(uid),
                                  load_loans(store, uid), offers(store), voice=voice)
    except advisor.AdvisorError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception:
        return jsonify({"error": "Ritu couldn't answer just now. Try again in a moment."}), 502

    audio = None
    if voice and os.getenv("SARVAM_API_KEY"):
        try:
            from core.respond import pick_language
            from core.speak import speak_bytes
            lang = pick_language(message, None, "en-IN")
            audio = base64.b64encode(speak_bytes(reply, language_code=lang)).decode("ascii")
        except Exception:
            audio = None  # text still works
    return jsonify({"reply": reply, "audio": audio, "provider": used})


@bp.route("/api/ritu/listen", methods=["POST"])
@auth.login_required
def ritu_listen():
    """Voice question -> text (Sarvam speech-to-text)."""
    if not os.getenv("SARVAM_API_KEY"):
        return jsonify({"error": "Voice isn't set up. Type your question instead."}), 503
    if limits.too_fast("listen:" + user_id(), 6, 60):
        return jsonify({"error": "Slow down a little. Try again in a minute."}), 429
    audio = request.files.get("audio")
    if not audio:
        return jsonify({"error": "No audio received."}), 400
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        audio.save(path)
        from core.listen import transcribe
        text, _lang = transcribe(path)
    except Exception:
        return jsonify({"error": "Couldn't hear that. Try again or type instead."}), 502
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return jsonify({"text": (text or "").strip()})


# ------------------------------------------------------------ app home

@bp.route("/api/home")
@auth.login_required
def home_data():
    """Everything the app's home screen needs, in one call."""
    store, err = store_or_error()
    if err:
        return err
    uid = user_id()
    profile = store.get_profile(uid) or {}
    loans = load_loans(store, uid)
    bank_offers = offers(store)
    plans = {}
    if loans:
        for extra in (2000, 5000, 10000):
            plans[str(extra)] = L.payoff_plan(loans, extra, "avalanche")
    products = sorted({o["product"] for o in bank_offers} & set(L.OFFERED_TYPES))
    elig = {t: L.eligibility(profile.get("salary"), loans, bank_offers, t, cibil_score=profile.get("cibil_score")) for t in products} if profile.get("salary") else {}
    from core import report
    return jsonify({
        "user": auth.current_user(),
        "profile": profile,
        "overview": L.overview(loans, profile.get("salary")),
        "transfers": L.savings_finder(loans, bank_offers),
        "best_banks": L.best_banks(loans, bank_offers, profile),
        "bank_list": bank_list(bank_offers),
        "consolidatable": [l["id"] for l in loans if l["type"] in L.CONSOLIDATABLE],
        "plans": plans,
        "eligibility": elig,
        "requests": store.list_requests(uid),
        "loan_types": L.LOAN_TYPES,
        "kinds": REQUEST_KINDS,
        "report_reader": report.enabled(),
        "is_admin": auth.is_admin(),
        "voice": bool(os.getenv("SARVAM_API_KEY")),
    })


def bank_list(bank_offers):
    """Every active partner bank, grouped by loan type, lowest rate first."""
    out = []
    for key in L.OFFERED_TYPES:
        label = L.LOAN_TYPES[key]
        rows = sorted((o for o in bank_offers if o.get("product") == key and o.get("active", True)),
                      key=lambda o: float(o["rate_min"]))
        if rows:
            out.append({"product": key, "label": label, "banks": [{
                "name": o["name"], "rate_min": float(o["rate_min"]),
                "rate_max": float(o.get("rate_max") or o["rate_min"]),
                "fee_pct": float(o.get("processing_fee_pct") or 0),
                "max_tenure_months": o.get("max_tenure_months"),
            } for o in rows]})
    return out


@bp.route("/api/consolidate", methods=["POST"])
@auth.login_required
def consolidate_quote():
    """What merging the chosen loans into one would look like, per bank."""
    store, err = store_or_error()
    if err:
        return err
    uid = user_id()
    ids = set((request.get_json(silent=True) or {}).get("loan_ids") or [])
    loans = load_loans(store, uid)
    profile = store.get_profile(uid) or {}
    return jsonify(L.consolidation([l for l in loans if l["id"] in ids], offers(store), profile, loans))


# ---------------------------------------------------------------- CIBIL

@bp.route("/api/cibil", methods=["PUT"])
@auth.login_required
def save_score():
    store, err = store_or_error()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        score = int(str(data.get("score") or "").strip())
    except ValueError:
        score = 0
    if not 300 <= score <= 900:
        return jsonify({"error": "A CIBIL score is between 300 and 900."}), 400
    from datetime import date
    profile = store.upsert_profile(user_id(), {"cibil_score": score, "cibil_date": date.today().isoformat()})
    log(store, "cibil_score", f"Score {score} (typed in)", {"score": score})
    return jsonify({"profile": profile})


@bp.route("/api/cibil/report", methods=["POST"])
@auth.login_required
def upload_report():
    """Customer uploads the CIBIL PDF. We keep it privately for the team and,
    when the report reader is on, return the score and open loans to check."""
    store, err = store_or_error()
    if err:
        return err
    from core import report
    if limits.over_daily(store, user_id(), "cibil_report") or limits.too_fast("report:" + user_id(), 10, 600):
        return jsonify({"error": limits.MESSAGES["cibil_report"]}), 429
    if request.form.get("consent") != "yes":
        return jsonify({"error": "Tick the box to let Credwise read your report."}), 400
    f = request.files.get("report")
    if not f:
        return jsonify({"error": "Choose the PDF report from CIBIL."}), 400
    data = f.read(report.MAX_BYTES + 1)
    if len(data) > report.MAX_BYTES:
        return jsonify({"error": "That file is over 4 MB. Download the report again from CIBIL as a PDF."}), 400
    if not data.startswith(b"%PDF"):
        return jsonify({"error": "That file isn't a PDF. Choose the report PDF from CIBIL."}), 400
    password = (request.form.get("password") or "").strip()[:40] or None
    try:
        readable = report.unlock(data, password)
    except report.ReportError as exc:
        code = str(exc)
        if code == "PASSWORD_NEEDED":
            return jsonify({"error": "This report is password-protected. Enter its password.", "needs_password": True}), 400
        if code == "WRONG_PASSWORD":
            return jsonify({"error": "That password didn't open the report. Try again.", "needs_password": True}), 400
        return jsonify({"error": code}), 400

    uid = user_id()
    old = (store.get_profile(uid) or {}).get("cibil_report")
    try:
        path = store.save_report(uid, readable)
    except Exception:
        return jsonify({"error": "Couldn't save the report. Try again in a minute."}), 502
    store.upsert_profile(uid, {"cibil_report": path, "cibil_report_at": store_now()})
    if old and old != path:  # keep only the latest report
        try:
            store.delete_report(old)
        except Exception:
            pass

    result, problem, why = None, None, ""
    if report.enabled():
        report.LAST_FAILURE["detail"] = ""
        try:
            result = report.read(readable)
        except report.ReportError as exc:
            problem = str(exc)
            why = report.LAST_FAILURE["detail"] or problem
        except Exception as exc:   # never lose the upload over a reading bug
            problem = "Couldn't read your report just now. Try again in a minute, or type your score."
            why = f"{type(exc).__name__}: {str(exc)[:200]}"
            print("[report] unexpected:", why)
    else:
        problem = "Your report is saved and our executive will go through it. You can type your score now."

    if result and result.get("score"):
        from datetime import date
        store.upsert_profile(uid, {"cibil_score": result["score"],
                                   "cibil_date": result.get("report_date") or date.today().isoformat()})
    n = len((result or {}).get("accounts") or [])
    log(store, "cibil_report",
        (f"Score {result['score']} · " if result and result.get("score") else "") +
        (f"{n} open account{'s' if n != 1 else ''} found" if result else "Report saved, not read automatically"),
        {"path": path, "score": (result or {}).get("score"), "accounts": (result or {}).get("accounts"),
         "problem": why or None})
    return jsonify({"saved": True, "result": result, "message": problem})
