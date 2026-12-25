"""Run: python -m pytest tests  (or: python tests/test_loans.py)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import loans as L


def close(a, b, tol=1.0):
    assert abs(a - b) <= tol, f"{a} != {b}"


def test_emi_matches_bank_calculators():
    close(L.emi(100000, 12, 12), 8884.88, 0.01)        # ₹1L, 12%, 1 yr
    close(L.emi(500000, 10.5, 60), 10746.95, 0.05)     # ₹5L, 10.5%, 5 yr
    close(L.emi(3000000, 8.5, 240), 26035, 0.5)        # ₹30L, 8.5%, 20 yr (banks quote ₹26,035)
    close(L.emi(60000, 0, 12), 5000, 0.001)


def test_months_and_interest_roundtrip():
    p, r, n = 500000, 14, 48
    e = L.emi(p, r, n)
    assert L.months_to_close(p, r, e) == n
    close(L.interest_left(p, r, e), e * n - p, 2)
    assert L.months_to_close(100000, 24, 1500) is None   # EMI below monthly interest (2000)
    close(L.max_principal(e, r, n), p, 1)


def test_clean_loan_validation():
    ok = L.clean_loan({"type": "personal", "lender": "X", "outstanding": "3,00,000", "rate": "14", "emi": "10250"})
    assert ok["outstanding"] == 300000 and ok["foreclosure_pct"] == 4.0
    for bad, msg in [({"outstanding": "", "rate": 10, "emi": 100}, "missing"),
                     ({"outstanding": 100000, "rate": 140, "emi": 5000}, "too high"),
                     ({"outstanding": 100000, "rate": 24, "emi": 1500}, "never close")]:
        try:
            L.clean_loan(bad); assert False, "should fail"
        except ValueError as e:
            assert msg in str(e), e


def test_payoff_plan_extra_saves_money_and_avalanche_targets_costliest():
    loans = [
        L.clean_loan({"type": "credit_card", "outstanding": 80000, "rate": 36, "emi": 4000}),
        L.clean_loan({"type": "personal", "outstanding": 300000, "rate": 14, "emi": 10250}),
        L.clean_loan({"type": "car", "outstanding": 400000, "rate": 9.5, "emi": 9000}),
    ]
    usual = L.payoff_plan(loans, 0)
    total_interest = sum(L.interest_left(l["outstanding"], l["rate"], l["emi"]) for l in loans)
    close(usual["usual_interest"], total_interest, 5)
    plan = L.payoff_plan(loans, 5000, "avalanche")
    assert plan["interest_saved"] > 0 and plan["months_saved"] > 0
    assert plan["order"][0]["type"] == "credit_card"          # 36% closed first
    snow = L.payoff_plan(loans, 5000, "snowball")
    assert snow["order"][0]["type"] == "credit_card"           # also smallest balance
    assert plan["plan_interest"] <= snow["plan_interest"] + 1  # avalanche never costs more


def test_transfer_only_when_net_positive():
    loan = L.clean_loan({"type": "personal", "outstanding": 300000, "rate": 16, "emi": 10550})
    offers = [
        {"id": "a", "name": "Bank A", "product": "personal", "rate_min": 10.5, "rate_max": 13, "processing_fee_pct": 1},
        {"id": "b", "name": "Bank B", "product": "personal", "rate_min": 15.8, "rate_max": 16, "processing_fee_pct": 2},
        {"id": "c", "name": "Bank C", "product": "home", "rate_min": 8, "rate_max": 9},
    ]
    opts = L.transfer_options(loan, offers)
    assert [o["bank"] for o in opts] == ["Bank A"], opts        # B saves less than its fees, C wrong product
    a = opts[0]
    assert a["best"]["net_saving"] > a["cautious"]["net_saving"]
    close(a["processing_fee"], 3000) ; close(a["foreclosure_charge"], 12000)


def test_foir_cap_follows_salary_slabs():
    assert L.foir_cap(20000) == 0.60 and L.foir_cap(69999) == 0.60
    assert L.foir_cap(70000) == 0.70 and L.foir_cap(238000) == 0.70


def test_foir_obligations_home_vehicle_emi_and_1pct_gold():
    new_emi = L.emi(3000000, 11, 72)                           # calculator sheet example
    close(new_emi, 57102.24, 0.01)
    mk = lambda t, out, emi: L.clean_loan({"type": t, "outstanding": out, "rate": 9, "emi": emi})
    assert L.foir_obligation(mk("home", 2242040, 21000)) == 21000
    assert L.foir_obligation(mk("car", 400000, 9000)) == 9000
    assert L.foir_obligation(mk("two_wheeler", 60000, 3000)) == 3000
    assert L.foir_obligation(mk("gold", 200000, 17500)) == 2000            # 1% of outstanding, not its EMI
    for t in ("personal", "credit_card", "education", "business", "consumer", "other"):
        assert L.foir_obligation(mk(t, 100000, 5000)) == 0, t               # not counted


def test_eligibility_uses_foir():
    loans = [L.clean_loan({"type": "car", "outstanding": 400000, "rate": 9.5, "emi": 9000}),
             L.clean_loan({"type": "gold", "outstanding": 100000, "rate": 9, "emi": 9000}),
             L.clean_loan({"type": "personal", "outstanding": 300000, "rate": 16, "emi": 10500})]
    offers = [{"id": "a", "name": "Bank A", "product": "personal", "rate_min": 11, "max_tenure_months": 60}]
    e = L.eligibility(80000, loans, offers, "personal")
    assert e["foir_pct"] == 70 and e["emi_room"] == 56000 - 9000 - 1000     # personal loan not counted
    close(e["offers"][0]["max_amount"], round(L.max_principal(46000, 11, 60), -3), 1)
    assert L.eligibility(60000, loans, offers)["emi_room"] == 36000 - 10000  # below 70K: 60%
    assert L.eligibility(10000, loans, offers)["emi_room"] == 0


def test_fresh_loan_banks_ranked_by_rate_under_foir():
    loans = [L.clean_loan({"type": "car", "outstanding": 400000, "rate": 9.5, "emi": 9000})]
    offers = [
        {"id": "a", "name": "Bank A", "product": "personal", "rate_min": 12, "rate_max": 14, "max_tenure_months": 60},
        {"id": "b", "name": "Bank B", "product": "personal", "rate_min": 10.5, "rate_max": 13, "max_tenure_months": 72},
        {"id": "h", "name": "Bank H", "product": "home", "rate_min": 8, "max_tenure_months": 240},
    ]
    e = L.eligibility(100000, loans, offers, "personal", cibil_score=780)
    assert [o["bank"] for o in e["offers"]] == ["Bank B", "Bank A"]        # lowest rate first, home offer left out
    assert e["offers"][0]["rate"] == 10.5                                    # 750+ CIBIL gets the bottom of the range
    room = 100000 * 0.70 - 9000
    assert e["emi_room"] == room and e["foir_now"] == 9
    close(e["offers"][0]["max_amount"], round(L.max_principal(room, 10.5, 60), -3), 1)   # personal capped at 60 months
    full = L.eligibility(20000, loans + [L.clean_loan({"type": "home", "outstanding": 900000, "rate": 8, "emi": 8000})], offers)
    assert full["emi_room"] == 0 and all(o["max_amount"] == 0 for o in full["offers"])   # still listed, nothing to lend


def _pl(amount, rate, months, kind="personal"):
    return L.clean_loan({"type": kind, "outstanding": amount, "rate": rate, "emi": round(L.emi(amount, rate, months))})


AXIS_TEST_OFFERS = [
    {"id": "axis", "name": "Axis Bank", "product": "personal", "rate_min": 10.5, "rate_max": 12, "processing_fee_pct": 1, "max_tenure_months": 84},
    {"id": "a", "name": "Bank A", "product": "personal", "rate_min": 9.9, "rate_max": 11, "processing_fee_pct": 1, "max_tenure_months": 84},
]


def test_axis_first_when_profile_matches_policy():
    loans = [_pl(600000, 16, 60), _pl(400000, 15, 48), _pl(250000, 16, 36),
             _pl(200000, 9, 12, "gold")]
    profile = {"salary": 100000, "cibil_score": 780}
    banks = L.best_banks(loans, AXIS_TEST_OFFERS, profile)
    assert banks[0]["bank"] == "Axis Bank" and banks[0]["policy_match"], banks[0].get("policy_checks")
    assert banks[1]["bank"] == "Bank A"                         # cheaper, but Axis policy wins the top spot
    assert banks[0]["policy_tenure_months"] == 84               # under 50L and salary 75K+
    assert all(m["tenure_months"] <= 84 for m in banks[0]["loans"])


def test_axis_not_first_when_policy_fails():
    loans = [_pl(600000, 16, 60), _pl(400000, 15, 48), _pl(250000, 16, 36)]
    low_salary = L.best_banks(loans, AXIS_TEST_OFFERS, {"salary": 25000, "cibil_score": 780})
    assert not any(b["policy_match"] for b in low_salary)
    assert low_salary[0]["bank"] == "Bank A"
    small = L.best_banks([_pl(300000, 16, 60)], AXIS_TEST_OFFERS, {"salary": 100000, "cibil_score": 780})
    assert not any(b["policy_match"] for b in small)            # policy is for loans above ₹10 lakh
    no_salary = L.best_banks(loans, AXIS_TEST_OFFERS, {"cibil_score": 780})
    assert not any(b["policy_match"] for b in no_salary)
    # FOIR: a big home loan EMI that stays leaves no room under 60% (salary below 70K)
    heavy = loans + [L.clean_loan({"type": "home", "outstanding": 3000000, "rate": 8.5, "emi": 26000})]
    tight = L.best_banks(heavy, AXIS_TEST_OFFERS, {"salary": 50000, "cibil_score": 780})
    axis = next(b for b in tight if b["bank"] == "Axis Bank")
    assert not axis["policy_match"] and axis["foir_after"] > 60


def test_axis_card_moved_means_5_years():
    loans = [_pl(600000, 16, 60), _pl(400000, 15, 48),
             L.clean_loan({"type": "credit_card", "outstanding": 150000, "rate": 36, "emi": 7500})]
    banks = L.best_banks(loans, AXIS_TEST_OFFERS, {"salary": 100000, "cibil_score": 780})
    axis = banks[0]
    assert axis["bank"] == "Axis Bank" and axis["policy_match"]
    assert axis["policy_tenure_months"] == 60
    assert any("(max 70%)" in c["text"] for c in axis["policy_checks"])


def test_axis_moves_at_most_5_personal_loans():
    loans = [_pl(250000, 16, 48) for _ in range(7)]
    axis = next(b for b in L.best_banks(loans, AXIS_TEST_OFFERS, {"salary": 150000, "cibil_score": 780})
                if b["bank"] == "Axis Bank")
    assert len(axis["loans"]) == 5


def _offer(name, rate=10.5):
    return {"id": name.split()[0].lower(), "name": name, "product": "personal", "rate_min": rate,
            "rate_max": rate + 1.5, "processing_fee_pct": 1, "max_tenure_months": 84}


def _policy_entry(loans, offers, profile, bank):
    return next(b for b in L.best_banks(loans, offers, profile, limit=20) if b["bank"] == bank)


def test_every_policy_bank_has_valid_rules():
    for p in L.BANK_POLICIES:
        assert p["tiers"] and p["min_salary"] and p["max_personal"], p["bank"]
        assert L.policy_for(p["bank"]) is p
    assert L.policy_for("HDFC Bank")["bank"] != L.policy_for("IDFC FIRST Bank")["bank"]


def test_kotak_indusind_hdfc_never_move_credit_cards():
    loans = [_pl(700000, 16, 60), _pl(500000, 15, 48),
             L.clean_loan({"type": "credit_card", "lender": "SBI Card", "outstanding": 100000, "rate": 36, "emi": 5000})]
    offers = [_offer("Kotak Mahindra Bank"), _offer("IndusInd Bank"), _offer("HDFC Bank")]
    for bank in ("Kotak Mahindra Bank", "IndusInd Bank", "HDFC Bank"):
        e = _policy_entry(loans, offers, {"salary": 120000, "cibil_score": 780}, bank)
        assert all(m["type"] != "credit_card" for m in e["loans"]), bank
        assert e["policy_match"], (bank, e["policy_checks"])


def test_hdfc_needs_35k_salary_and_moves_3_loans_at_most():
    loans = [_pl(400000, 16, 48) for _ in range(5)]
    offers = [_offer("HDFC Bank")]
    e = _policy_entry(loans, offers, {"salary": 150000, "cibil_score": 780}, "HDFC Bank")
    assert len(e["loans"]) == 3 and e["policy_tenure_months"] == 72     # below ₹2L salary: 6 years
    assert e["policy_match"], e["policy_checks"]
    rich = _policy_entry(loans, offers, {"salary": 250000, "cibil_score": 780}, "HDFC Bank")
    assert rich["policy_tenure_months"] == 84                           # ₹2L+ salary: 7 years
    poor = _policy_entry([_pl(600000, 16, 60), _pl(500000, 15, 60)], offers, {"salary": 32000, "cibil_score": 780}, "HDFC Bank")
    assert not poor["policy_match"]


def test_policy_foir_uses_the_salary_cap_and_counts_only_home_vehicle_gold():
    loans = [_pl(600000, 16, 60), _pl(500000, 15, 60),
             L.clean_loan({"type": "home", "lender": "SBI", "outstanding": 2000000, "rate": 8.5, "emi": 17000})]
    rich = _policy_entry(loans, [_offer("IndusInd Bank")], {"salary": 75000, "cibil_score": 780}, "IndusInd Bank")
    assert 60 < rich["foir_after"] * 75 / 65 and rich["foir_after"] <= 70 and rich["policy_match"], rich["policy_checks"]
    poor = _policy_entry(loans, [_offer("IndusInd Bank")], {"salary": 65000, "cibil_score": 780}, "IndusInd Bank")
    assert poor["foir_after"] > 60 and not poor["policy_match"], poor["foir_after"]          # 60% below 70K
    # A credit card kept adds nothing; a gold loan kept adds 1% of its outstanding (5L -> +5K)
    card = L.clean_loan({"type": "credit_card", "lender": "SBI Card", "outstanding": 200000, "rate": 36, "emi": 7000})
    gold = L.clean_loan({"type": "gold", "lender": "Muthoot", "outstanding": 500000, "rate": 12, "emi": 20000})
    with_card = _policy_entry(loans + [card], [_offer("IndusInd Bank")], {"salary": 75000, "cibil_score": 780}, "IndusInd Bank")
    assert with_card["foir_after"] == rich["foir_after"]
    with_gold = _policy_entry(loans + [gold], [_offer("IndusInd Bank")], {"salary": 75000, "cibil_score": 780}, "IndusInd Bank")
    assert abs((with_gold["foir_after"] - rich["foir_after"]) - 5000 / 75000 * 100) <= 1


def test_idfc_lender_limit_and_card_transfer():
    base = [_pl(600000, 16, 60), _pl(500000, 15, 60),
            L.clean_loan({"type": "credit_card", "lender": "SBI Card", "outstanding": 100000, "rate": 36, "emi": 5000})]
    e = _policy_entry(base, [_offer("IDFC FIRST Bank")], {"salary": 120000, "cibil_score": 780}, "IDFC FIRST Bank")
    assert any(m["type"] == "credit_card" for m in e["loans"]) and e["policy_match"]
    many = base + [L.clean_loan({"type": t, "lender": n, "outstanding": 200000, "rate": 8, "emi": 9000})
                   for t, n in (("car", "Tata Capital"), ("home", "LIC Housing"), ("gold", "Muthoot"), ("two_wheeler", "Hero FinCorp"))]
    e2 = _policy_entry(many, [_offer("IDFC FIRST Bank")], {"salary": 200000, "cibil_score": 780}, "IDFC FIRST Bank")
    assert not e2["policy_match"]                                        # 4 other lenders left


def test_matching_policy_banks_come_first_cheapest_saving_order():
    loans = [_pl(700000, 16, 60), _pl(500000, 15, 48)]
    offers = [_offer("Axis Bank", 11), _offer("HDFC Bank", 10.5), _offer("Some Other Bank", 9.5)]
    banks = L.best_banks(loans, offers, {"salary": 120000, "cibil_score": 780})
    assert [b["bank"] for b in banks] == ["HDFC Bank", "Axis Bank", "Some Other Bank"]


def test_cibil_import_keeps_only_active_loans_and_cards():
    from core import report
    raw = {"score": 760, "accounts": [
        {"type": "personal", "lender": "HDFC Bank", "outstanding": 300000, "emi": 9000, "status": "Active"},
        {"type": "credit_card", "lender": "SBI Card", "outstanding": 45000, "status": "active"},
        {"type": "personal", "lender": "Bajaj Finance", "outstanding": 120000, "status": "Closed"},
        {"type": "car", "lender": "ICICI Bank", "outstanding": 50000, "status": "active", "closed_on": "Mar 2025"},
        {"type": "personal", "lender": "Tata Capital", "outstanding": 80000, "status": "Settled"},
        {"type": "credit_card", "lender": "Axis Bank", "outstanding": 20000, "status": "Written Off"},
        {"type": "personal", "lender": "Kotak", "outstanding": 0, "status": "active"},
        {"type": "home", "lender": "LIC Housing", "outstanding": 2500000, "emi": 22000, "closed_on": None},
    ]}
    kept = [a["lender"] for a in report._clean(raw)["accounts"]]
    assert kept == ["HDFC Bank", "SBI Card", "LIC Housing"], kept


def test_inr_grouping():
    assert L.inr(1234567) == "₹12,34,567"
    assert L.inr(999) == "₹999"
    assert L.inr(100000) == "₹1,00,000"
    assert L.inr(-2500) == "-₹2,500"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)


def test_report_gaps_are_estimated_and_loans_can_be_saved():
    from datetime import date
    today = date(2026, 12, 25)
    base = {"lender": "X", "opened": "Mar 2025", "rate": None, "emi": None}
    for kind in L.LOAN_TYPES:
        for left in (900, 351096, 4001635):
            a = L.estimate_missing({**base, "type": kind, "outstanding": left}, today)
            assert a["rate_estimated"] and a["rate"] == L.TYPICAL_RATE[kind]
            assert a["emi_estimated"] == (kind != "credit_card")
            L.clean_loan(a)   # must be accepted as it stands


def test_report_numbers_are_never_overwritten():
    from datetime import date
    a = L.estimate_missing({"type": "personal", "outstanding": 808680, "rate": 14.5, "emi": 21000,
                            "opened": "Mar 2026"}, date(2026, 12, 25))
    assert (a["rate"], a["emi"], a["rate_estimated"], a["emi_estimated"]) == (14.5, 21000, False, False)


def test_rate_worked_out_from_sanctioned_amount_tenure_and_emi():
    from datetime import date
    pay = round(L.emi(500000, 11.5, 60))
    a = L.estimate_missing({"type": "car", "outstanding": 351096, "rate": None, "emi": pay, "sanctioned": 500000,
                            "tenure_months": 60, "opened": "Mar 2025"}, date(2026, 12, 25))
    assert abs(a["rate"] - 11.5) < 0.2 and a["rate_estimated"] and not a["emi_estimated"]


def test_interest_only_emi_does_not_block_saving():
    from datetime import date
    a = L.estimate_missing({"type": "personal", "lender": "BAJAJ FIN LTD", "outstanding": 808680, "rate": 14.5,
                            "emi": 9619, "opened": "Mar 2026"}, date(2026, 12, 25))
    assert a["reported_emi"] == 9619 and a["emi_estimated"] and a["rate"] == 14.5
    L.clean_loan(a)
    for rate in (None, 14.0):   # tiny printed EMI, with and without a printed rate
        L.clean_loan(L.estimate_missing({"type": "home", "lender": "X", "outstanding": 4000000, "rate": rate,
                                         "emi": 500, "opened": None}, date(2026, 12, 25)))
