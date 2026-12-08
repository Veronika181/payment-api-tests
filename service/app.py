"""Demo Bank payment service: a small, simulated SEPA payment API to test against.

Three interfaces over one set of business rules:
  * REST + JSON  POST /api/payments, GET /api/payments/{id}
  * ISO 20022    POST /api/payments/pain001  (pain.001 in, pacs.002 out)
  * SOAP 1.1     POST /soap/PaymentStatusService  (WSDL at ?wsdl)

The rules are a model for testing, not a real bank's implementation.
"""
from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from lxml import etree
from lxml.builder import ElementMaker
from pydantic import BaseModel, Field

from . import db
from .events import PAYMENTS_TOPIC, Publisher
from .iban import is_valid_bic, is_valid_iban, normalize_iban

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
PAIN_NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
PACS_NS = "urn:iso:std:iso:20022:tech:xsd:pacs.002.001.10"
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SVC_NS = "urn:demobank:payments:status:v1"

# Default limit for instant payments in this model bank (a bank-side rule, configurable).
DEFAULT_INST_LIMIT = Decimal("100000.00")


class PaymentRequest(BaseModel):
    endToEndId: str = Field(min_length=1, max_length=35)
    scheme: str = Field(pattern="^(SCT|SCT_INST)$")
    debtorIban: str
    creditorIban: str
    creditorName: str = Field(min_length=1, max_length=70)
    creditorBic: str | None = None
    amount: str
    currency: str
    remittanceInfo: str | None = Field(default=None, max_length=140)


@dataclass
class Result:
    payment_id: int
    end_to_end_id: str
    status: str
    reason_code: str | None

    def as_json(self) -> dict:
        return {
            "id": self.payment_id,
            "endToEndId": self.end_to_end_id,
            "status": self.status,
            "reasonCode": self.reason_code,
        }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_cents(amount: str) -> int | None:
    """Return the amount in cents, or None if it is not a positive amount with at most 2 decimals."""
    try:
        value = Decimal(amount)
    except (InvalidOperation, TypeError):
        return None
    if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -2:
        return None
    return int(value * 100)


class PaymentService:
    def __init__(self, conn: sqlite3.Connection, publisher: Publisher, inst_limit: Decimal) -> None:
        self.conn = conn
        self.publisher = publisher
        self.inst_limit_cents = int(inst_limit * 100)

    def _reason(self, req: PaymentRequest, debtor: str, creditor: str, cents: int | None) -> str | None:
        """Return an ISO 20022 status reason code if the payment must be rejected."""
        if req.currency != "EUR":
            return "AM03"  # NotAllowedCurrency
        if cents is None:
            return "AM12"  # InvalidAmount
        if not is_valid_iban(debtor):
            return "AC02"  # InvalidDebtorAccountNumber
        if not is_valid_iban(creditor):
            return "AC03"  # InvalidCreditorAccountNumber
        if req.creditorBic is not None and not is_valid_bic(req.creditorBic):
            return "RC01"  # BankIdentifierIncorrect
        account = self.conn.execute(
            "SELECT balance_cents, blocked FROM accounts WHERE iban = ?", (debtor,)
        ).fetchone()
        if account is None:
            return "AC02"
        if account["blocked"]:
            return "AC06"  # BlockedAccount
        if req.scheme == "SCT_INST" and cents > self.inst_limit_cents:
            return "AM02"  # NotAllowedAmount
        duplicate = self.conn.execute(
            "SELECT 1 FROM payments WHERE debtor_iban = ? AND end_to_end_id = ? AND status <> 'RJCT'",
            (debtor, req.endToEndId),
        ).fetchone()
        if duplicate:
            return "AM05"  # Duplication
        if account["balance_cents"] < cents:
            return "AM04"  # InsufficientFunds
        return None

    def submit(self, req: PaymentRequest) -> Result:
        debtor = normalize_iban(req.debtorIban)
        creditor = normalize_iban(req.creditorIban)
        cents = _to_cents(req.amount)
        with self.conn:  # one transaction: booking and the payment record succeed or fail together
            reason = self._reason(req, debtor, creditor, cents)
            if reason is None:
                status = "ACSC" if req.scheme == "SCT_INST" else "ACCP"
                self.conn.execute(
                    "UPDATE accounts SET balance_cents = balance_cents - ? WHERE iban = ?", (cents, debtor)
                )
            else:
                status = "RJCT"
            cur = self.conn.execute(
                """INSERT INTO payments (end_to_end_id, scheme, debtor_iban, creditor_iban, creditor_name,
                                         amount_cents, currency, status, reason_code, remittance_info)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (req.endToEndId, req.scheme, debtor, creditor, req.creditorName, cents or 0,
                 req.currency, status, reason, req.remittanceInfo),
            )
            payment_id = cur.lastrowid
            if status != "RJCT":
                # Inside the transaction: if the event cannot be published, the booking is rolled back.
                self.publisher.publish(PAYMENTS_TOPIC, req.endToEndId, {
                    "paymentId": payment_id,
                    "endToEndId": req.endToEndId,
                    "scheme": req.scheme,
                    "status": status,
                    "debtorIban": debtor,
                    "creditorIban": creditor,
                    "amount": f"{Decimal(cents) / 100:.2f}",
                    "currency": req.currency,
                })
        return Result(payment_id, req.endToEndId, status, reason)

    def find(self, payment_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()

    def find_by_e2e(self, end_to_end_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM payments WHERE end_to_end_id = ? ORDER BY id DESC LIMIT 1", (end_to_end_id,)
        ).fetchone()


# ---------------------------------------------------------------- ISO 20022 helpers

def _pacs002(original_msg_id: str, group_status: str, group_reason: str | None,
             tx_results: list[Result]) -> bytes:
    E = ElementMaker(namespace=PACS_NS, nsmap={None: PACS_NS})
    grp = E.OrgnlGrpInfAndSts(
        E.OrgnlMsgId(original_msg_id),
        E.OrgnlMsgNmId("pain.001.001.09"),
        E.GrpSts(group_status),
    )
    if group_reason:
        grp.append(E.StsRsnInf(E.Rsn(E.Cd(group_reason))))
    report = E.FIToFIPmtStsRpt(
        E.GrpHdr(E.MsgId(f"DEMO-{uuid.uuid4().hex[:16].upper()}"), E.CreDtTm(_now())),
        grp,
    )
    for r in tx_results:
        tx = E.TxInfAndSts(E.OrgnlEndToEndId(r.end_to_end_id), E.TxSts(r.status))
        if r.reason_code:
            tx.append(E.StsRsnInf(E.Rsn(E.Cd(r.reason_code))))
        report.append(tx)
    return etree.tostring(E.Document(report), xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _group_status(results: list[Result]) -> str:
    statuses = {r.status for r in results}
    if statuses == {"RJCT"}:
        return "RJCT"
    if "RJCT" in statuses:
        return "PART"  # PartiallyAccepted
    return "ACSC" if statuses == {"ACSC"} else "ACCP"


def _parse_xml(raw: bytes) -> etree._Element | None:
    """Parse untrusted XML: no DTD, no entities, no network. Returns None if it is not acceptable."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        doc = etree.fromstring(raw, parser=parser)
    except etree.XMLSyntaxError:
        return None
    if doc.getroottree().docinfo.doctype:
        return None  # payment messages never need a DOCTYPE; refusing it closes XXE and entity tricks
    return doc


def _soap(body: etree._Element, status_code: int = 200) -> Response:
    env = etree.Element(f"{{{SOAP_NS}}}Envelope", nsmap={"soap": SOAP_NS, "ps": SVC_NS})
    etree.SubElement(env, f"{{{SOAP_NS}}}Body").append(body)
    return Response(etree.tostring(env, xml_declaration=True, encoding="UTF-8"),
                    status_code=status_code, media_type="text/xml; charset=utf-8")


def _soap_fault(code: str, message: str) -> Response:
    fault = etree.Element(f"{{{SOAP_NS}}}Fault")
    etree.SubElement(fault, "faultcode").text = f"soap:{code}"
    etree.SubElement(fault, "faultstring").text = message
    return _soap(fault, status_code=500)


# ---------------------------------------------------------------- application

def create_app(db_path: str, publisher: Publisher, inst_limit: Decimal = DEFAULT_INST_LIMIT) -> FastAPI:
    service = PaymentService(db.connect(db_path), publisher, inst_limit)
    xsd = etree.XMLSchema(etree.parse(str(SCHEMA_DIR / "pain.001.001.09-simplified.xsd")))
    wsdl = (SCHEMA_DIR / "PaymentStatusService.wsdl").read_bytes()
    app = FastAPI(title="Demo Bank payment service")
    app.state.service = service

    @app.post("/api/payments")
    def create_payment(req: PaymentRequest) -> JSONResponse:
        result = service.submit(req)
        return JSONResponse(result.as_json(), status_code=201 if result.status != "RJCT" else 422)

    @app.get("/api/payments/{payment_id}")
    def get_payment(payment_id: int) -> JSONResponse:
        row = service.find(payment_id)
        if row is None:
            return JSONResponse({"error": "Payment not found"}, status_code=404)
        return JSONResponse({
            "id": row["id"], "endToEndId": row["end_to_end_id"], "scheme": row["scheme"],
            "status": row["status"], "reasonCode": row["reason_code"],
            "amount": f"{Decimal(row['amount_cents']) / 100:.2f}", "currency": row["currency"],
        })

    @app.post("/api/payments/pain001")
    async def submit_pain001(request: Request) -> Response:
        doc = _parse_xml(await request.body())
        if doc is None or not xsd.validate(doc):
            body = _pacs002("UNKNOWN", "RJCT", "FF01", [])  # InvalidFileFormat
            return Response(body, status_code=400, media_type="application/xml")

        ns = {"p": PAIN_NS}
        msg_id = doc.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:MsgId", namespaces=ns)
        declared = int(doc.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:NbOfTxs", namespaces=ns))
        txs = doc.findall("p:CstmrCdtTrfInitn/p:PmtInf/p:CdtTrfTxInf", namespaces=ns)
        if declared != len(txs):
            body = _pacs002(msg_id, "RJCT", "AM18", [])  # InvalidNumberOfTransactions
            return Response(body, status_code=400, media_type="application/xml")

        pmt = doc.find("p:CstmrCdtTrfInitn/p:PmtInf", namespaces=ns)
        scheme = "SCT_INST" if pmt.findtext("p:PmtTpInf/p:LclInstrm/p:Cd", namespaces=ns) == "INST" else "SCT"
        debtor = pmt.findtext("p:DbtrAcct/p:Id/p:IBAN", namespaces=ns)
        results = []
        for tx in txs:
            amt = tx.find("p:Amt/p:InstdAmt", namespaces=ns)
            results.append(service.submit(PaymentRequest(
                endToEndId=tx.findtext("p:PmtId/p:EndToEndId", namespaces=ns),
                scheme=scheme,
                debtorIban=debtor,
                creditorIban=tx.findtext("p:CdtrAcct/p:Id/p:IBAN", namespaces=ns),
                creditorName=tx.findtext("p:Cdtr/p:Nm", namespaces=ns),
                creditorBic=tx.findtext("p:CdtrAgt/p:FinInstnId/p:BICFI", namespaces=ns),
                amount=amt.text,
                currency=amt.get("Ccy"),
                remittanceInfo=tx.findtext("p:RmtInf/p:Ustrd", namespaces=ns),
            )))
        body = _pacs002(msg_id, _group_status(results), None, results)
        return Response(body, media_type="application/xml")

    @app.get("/soap/PaymentStatusService")
    def get_wsdl() -> Response:
        return Response(wsdl, media_type="text/xml; charset=utf-8")

    @app.post("/soap/PaymentStatusService")
    async def soap_endpoint(request: Request) -> Response:
        env = _parse_xml(await request.body())
        if env is None:
            return _soap_fault("Client", "Request is not well-formed XML")
        e2e = env.findtext(f"{{{SOAP_NS}}}Body/{{{SVC_NS}}}GetPaymentStatusRequest/{{{SVC_NS}}}EndToEndId")
        if not e2e:
            return _soap_fault("Client", "EndToEndId is required")
        row = service.find_by_e2e(e2e.strip())
        if row is None:
            return _soap_fault("Client", "Payment not found")
        resp = etree.Element(f"{{{SVC_NS}}}GetPaymentStatusResponse")
        for name, value in (
            ("EndToEndId", row["end_to_end_id"]),
            ("Status", row["status"]),
            ("ReasonCode", row["reason_code"] or ""),
            ("Amount", f"{Decimal(row['amount_cents']) / 100:.2f}"),
            ("Currency", row["currency"]),
        ):
            etree.SubElement(resp, f"{{{SVC_NS}}}{name}").text = value
        return _soap(resp)

    return app
