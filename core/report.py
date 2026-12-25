"""Read a CIBIL (or other bureau) credit report PDF.

The customer uploads the PDF they downloaded free from cibil.com. Claude reads
it and returns ONLY what the app needs: the score, the report date, and each
open loan or card (type, lender, amount left, EMI, rate, month opened).
Names, PAN, addresses, phone numbers and account numbers are never returned
or stored by the app. The PDF itself is kept in private storage for the
Credwise team.

Reader: Claude, when ANTHROPIC_API_KEY is set. Without it, the PDF is saved
for the team and customers type their score.
"""
import base64
import io
import json
import os
import re
from datetime import date as Date

import requests

from core import claude, loans as L

MAX_BYTES = 4 * 1024 * 1024   # Vercel accepts request bodies up to about 4.5 MB

PROMPT = """This is an Indian credit bureau report (usually TransUnion CIBIL).
Extract the data below and reply with ONE JSON object only, no other text.

{
  "bureau": "CIBIL" | "Experian" | "Equifax" | "CRIF" | "unknown",
  "score": integer 300-900 or null,
  "report_date": "YYYY-MM-DD" or null,
  "accounts": [
    {
      "type": one of "personal","home","car","two_wheeler","credit_card","education","gold","business","consumer","other",
      "lender": member/bank name as printed, e.g. "HDFC Bank",
      "outstanding": current balance in rupees as a number,
      "emi": EMI / instalment amount in rupees as a number, or null if not shown,
      "rate": interest rate % per year as a number, or null if not shown,
      "sanctioned": sanctioned / disbursed loan amount in rupees as a number, or null if not shown (null for credit cards),
      "tenure_months": repayment tenure in months as a number, or null if not shown,
      "opened": "Mon YYYY" or null,
      "status": "active" | "closed" | "settled" | "written_off" | "other", from the account's status as printed,
      "closed_on": "Mon YYYY" if the report shows a Date Closed for it, else null
    }
  ]
}

Rules:
- Include ONLY loans and credit cards that are ACTIVE (open) today with a current balance above zero.
- Skip every account that is closed, has a Date Closed, is settled, written off, sold or transferred, or has a zero balance.
  Reports list closed accounts too: check each account's status and Date Closed before including it.
- Map account types: Personal Loan -> personal; Housing Loan / Property Loan -> home; Auto Loan / Used Car -> car;
  Two-Wheeler Loan -> two_wheeler; Credit Card -> credit_card; Education Loan -> education; Gold Loan -> gold;
  Business Loan -> business; Consumer Loan -> consumer; anything else -> other.
- Use numbers only (no commas, no rupee sign). If a value isn't in the report, use null. Never guess.
- Do NOT include names, PAN, dates of birth, addresses, phone numbers, emails or account numbers anywhere.
- If this isn't a credit report, reply {"error": "not_a_credit_report"}."""


class ReportError(RuntimeError):
    pass


def reader():
    if os.getenv("ANTHROPIC_API_KEY"):
        return "claude"
    return None


def enabled():
    return reader() is not None


def unlock(data, password=None):
    """Return PDF bytes Claude can read. Password-protected reports are
    decrypted with the password the customer types (often their date of birth)."""
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        return data
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        raise ReportError("That file doesn't look like a PDF. Choose the report PDF from CIBIL.")
    if not reader.is_encrypted:
        return data
    if not password:
        raise ReportError("PASSWORD_NEEDED")
    try:
        ok = reader.decrypt(password)
    except Exception:
        ok = 0
    if not ok:
        raise ReportError("WRONG_PASSWORD")
    out = PdfWriter()
    for page in reader.pages:
        out.add_page(page)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


CLOSED_WORDS = ("closed", "settled", "written", "write-off", "writeoff", "sold", "transferred")


def is_active(account):
    """Only loans and cards that are still open reach the customer. Closed,
    settled or written-off accounts, or any with a closed date, are dropped
    even if the AI includes them by mistake."""
    status = str(account.get("status") or "").strip().lower()
    if any(w in status for w in CLOSED_WORDS):
        return False
    closed_on = str(account.get("closed_on") or "").strip().lower()
    return closed_on in ("", "null", "none", "-", "na", "n/a")


def _clean(raw):
    """Keep only the fields we use, as safe types."""
    def num(v):
        try:
            v = float(str(v).replace(",", "").replace("₹", "").strip())
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None

    score = raw.get("score")
    try:
        score = int(score)
        if not 300 <= score <= 900:
            score = None
    except (TypeError, ValueError):
        score = None
    date = raw.get("report_date")
    if not (isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)):
        date = None
    accounts = []
    for a in (raw.get("accounts") or [])[:25]:
        if not isinstance(a, dict) or not is_active(a):
            continue
        out = num(a.get("outstanding"))
        if not out:
            continue
        t = a.get("type") if a.get("type") in L.LOAN_TYPES else "other"
        rate = num(a.get("rate"))
        if rate and rate > 60:
            rate = None
        tenure = num(a.get("tenure_months"))
        accounts.append(L.estimate_missing({
            "type": t,
            "type_label": L.LOAN_TYPES[t],
            "lender": str(a.get("lender") or "").strip()[:60],
            "outstanding": round(out, 0),
            "emi": round(num(a.get("emi")), 0) if num(a.get("emi")) else None,
            "rate": rate,
            "sanctioned": num(a.get("sanctioned")),
            "tenure_months": int(tenure) if tenure and 1 <= tenure <= 480 else None,
            "opened": str(a.get("opened") or "").strip()[:12] or None,
        }, Date.today()))
    return {"bureau": str(raw.get("bureau") or "unknown")[:12], "score": score, "report_date": date, "accounts": accounts}


def pdf_text(pdf_bytes):
    """The report's own text layer. CIBIL PDFs have one, and sending text is far
    faster for the AI than sending the whole PDF."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:60])
    except Exception:
        return ""
    text = re.sub(r"[ \t]+", " ", text)
    return text if len(text) >= 1500 else ""   # too little text: a scanned PDF, send the file instead


LAST_FAILURE = {"detail": ""}   # why the most recent read failed, for the activity log


def _claude_text(pdf_bytes):
    """Claude reads the report: its text when the PDF has a text layer, otherwise the PDF."""
    model = os.getenv("CLAUDE_REPORT_MODEL") or os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5"
    text = pdf_text(pdf_bytes)
    if text:
        content = [{"type": "text", "text": PROMPT + "\n\nREPORT TEXT:\n" + text[:180000]}]
    else:
        content = [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                   "data": base64.b64encode(pdf_bytes).decode("ascii")}},
                   {"type": "text", "text": PROMPT}]
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers=claude.headers(),
            json={"model": model, "max_tokens": 16000, "output_config": {"effort": "medium"},
                  "messages": [{"role": "user", "content": content}]},
            timeout=45,
        )
    except requests.Timeout:
        LAST_FAILURE["detail"] = f"{model}: timed out"
        raise ReportError("Couldn't read your report just now. Try again in a minute, or type your score.")
    except requests.RequestException as exc:
        LAST_FAILURE["detail"] = f"{model}: {type(exc).__name__}"
        raise ReportError("Couldn't read your report just now. Try again in a minute, or type your score.")
    if r.status_code >= 400:
        msg = ""
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        LAST_FAILURE["detail"] = f"{model}: {r.status_code} {msg[:150]}"
        print("[report] claude failed:", LAST_FAILURE["detail"])
        raise ReportError("Couldn't read your report just now. Try again in a minute, or type your score.")
    data = r.json()
    out = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    if not out.strip():
        LAST_FAILURE["detail"] = f"{model}: no text ({data.get('stop_reason', '?')})"
        raise ReportError("Couldn't read your report just now. Try again in a minute, or type your score.")
    return out


def read(pdf_bytes):
    which = reader()
    if not which:
        raise ReportError("Reading reports isn't switched on yet. Type your score instead.")
    return _parse(_claude_text(pdf_bytes))


def _parse(text):
    m = re.search(r"\{.*\}", text, re.S)
    try:
        raw = json.loads(m.group(0)) if m else {}
    except ValueError:
        raw = {}
    if raw.get("error") == "not_a_credit_report":
        LAST_FAILURE["detail"] = "AI said it isn't a credit report"
        raise ReportError("That doesn't look like a credit report. Upload the PDF you downloaded from CIBIL.")
    result = _clean(raw)
    if not result["score"] and not result["accounts"]:
        LAST_FAILURE["detail"] = f"AI answer had no score or loans ({len(text or '')} chars back)"
        raise ReportError("We couldn't find a score or loans in that report. Type your score instead.")
    return result
