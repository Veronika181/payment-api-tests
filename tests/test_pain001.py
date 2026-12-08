"""ISO 20022: pain.001 (payment order) in, pacs.002 (status report) out.

The response is checked with XPath, the same way a SoapUI XPath Match assertion works.
"""
from pathlib import Path

import pytest
from lxml import etree

PAIN = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
NS = {"p": PAIN, "s": "urn:iso:std:iso:20022:tech:xsd:pacs.002.001.10"}
TEMPLATE = (Path(__file__).parent / "data" / "pain001_two_tx.xml").read_bytes()


def pain001() -> etree._ElementTree:
    """A fresh copy of the valid message, to change one thing per test."""
    return etree.ElementTree(etree.fromstring(TEMPLATE))


def p(doc, xpath: str) -> etree._Element:
    return doc.xpath(xpath, namespaces=NS)[0]


def send(client, doc) -> tuple[int, etree._Element]:
    resp = client.post("/api/payments/pain001", content=etree.tostring(doc),
                       headers={"Content-Type": "application/xml"})
    return resp.status_code, etree.fromstring(resp.content)


def xp(report, xpath: str):
    return report.xpath(xpath, namespaces=NS)


@pytest.mark.smoke
def test_valid_batch_is_accepted(client):
    status, report = send(client, pain001())

    assert status == 200
    assert xp(report, "string(//s:OrgnlGrpInfAndSts/s:OrgnlMsgId)") == "MSG-2026-12-08-0001"
    assert xp(report, "string(//s:OrgnlGrpInfAndSts/s:OrgnlMsgNmId)") == "pain.001.001.09"
    assert xp(report, "string(//s:GrpSts)") == "ACCP"
    assert xp(report, "count(//s:TxInfAndSts)") == 2
    assert xp(report, "//s:TxInfAndSts/s:OrgnlEndToEndId/text()") == ["E2E-XML-0001", "E2E-XML-0002"]


def test_batch_debits_the_sum_of_all_transactions(client, balance):
    before = balance("CZ5401000000001111111111")

    send(client, pain001())

    assert balance("CZ5401000000001111111111") == before - (15000 + 4990)


def test_local_instrument_inst_makes_an_instant_payment(client):
    doc = pain001()
    tp = p(doc, "//p:PmtTpInf")
    etree.SubElement(etree.SubElement(tp, f"{{{PAIN}}}LclInstrm"), f"{{{PAIN}}}Cd").text = "INST"

    _, report = send(client, doc)

    assert xp(report, "string(//s:GrpSts)") == "ACSC"
    assert set(xp(report, "//s:TxSts/text()")) == {"ACSC"}


def test_one_bad_transaction_gives_partially_accepted(client):
    doc = pain001()
    p(doc, "(//p:CdtTrfTxInf)[2]/p:CdtrAcct/p:Id/p:IBAN").text = "NL92ABNA0417164300"  # bad check digits

    _, report = send(client, doc)

    assert xp(report, "string(//s:GrpSts)") == "PART"
    assert xp(report, "string(//s:TxInfAndSts[s:OrgnlEndToEndId='E2E-XML-0001']/s:TxSts)") == "ACCP"
    assert xp(report, "string(//s:TxInfAndSts[s:OrgnlEndToEndId='E2E-XML-0002']/s:TxSts)") == "RJCT"
    assert xp(report, "string(//s:TxInfAndSts[s:OrgnlEndToEndId='E2E-XML-0002']/s:StsRsnInf/s:Rsn/s:Cd)") == "AC03"


def test_sending_the_same_file_twice_rejects_every_transaction(client, balance):
    send(client, pain001())
    after_first = balance("CZ5401000000001111111111")

    _, report = send(client, pain001())

    assert xp(report, "string(//s:GrpSts)") == "RJCT"
    assert set(xp(report, "//s:StsRsnInf/s:Rsn/s:Cd/text()")) == {"AM05"}
    assert balance("CZ5401000000001111111111") == after_first


def test_wrong_number_of_transactions_is_rejected_with_am18(client):
    doc = pain001()
    p(doc, "//p:NbOfTxs").text = "3"

    status, report = send(client, doc)

    assert status == 400
    assert xp(report, "string(//s:GrpSts)") == "RJCT"
    assert xp(report, "string(//s:OrgnlGrpInfAndSts/s:StsRsnInf/s:Rsn/s:Cd)") == "AM18"
    assert xp(report, "count(//s:TxInfAndSts)") == 0


# ------------------------------------------------------------ XSD validation -> FF01

def _remove(doc, xpath):
    el = p(doc, xpath)
    el.getparent().remove(el)


@pytest.mark.parametrize("change, why", [
    (lambda d: setattr(p(d, "(//p:InstdAmt)[1]"), "text", "150.001"), "3 decimals"),
    (lambda d: setattr(p(d, "(//p:InstdAmt)[1]"), "text", "0.00"), "zero amount"),
    (lambda d: setattr(p(d, "(//p:InstdAmt)[1]"), "text", "1000000000.00"), "over SEPA maximum"),
    (lambda d: setattr(p(d, "//p:MsgId"), "text", "M" * 36), "MsgId longer than 35"),
    (lambda d: setattr(p(d, "//p:PmtMtd"), "text", "CHK"), "cheque is not a transfer"),
    (lambda d: setattr(p(d, "//p:SvcLvl/p:Cd"), "text", "URGP"), "not SEPA service level"),
    (lambda d: _remove(d, "(//p:CdtTrfTxInf)[1]/p:Cdtr"), "creditor missing"),
    (lambda d: p(d, "(//p:InstdAmt)[1]").attrib.pop("Ccy"), "currency attribute missing"),
])
def test_message_breaking_the_schema_is_rejected_with_ff01(client, change, why):
    doc = pain001()
    change(doc)

    status, report = send(client, doc)

    assert status == 400, why
    assert xp(report, "string(//s:GrpSts)") == "RJCT"
    assert xp(report, "string(//s:StsRsnInf/s:Rsn/s:Cd)") == "FF01"


def test_not_xml_at_all_is_rejected_with_ff01(client):
    resp = client.post("/api/payments/pain001", content=b"{\"not\": \"xml\"}",
                       headers={"Content-Type": "application/xml"})

    assert resp.status_code == 400
    assert etree.fromstring(resp.content).xpath("string(//s:StsRsnInf/s:Rsn/s:Cd)", namespaces=NS) == "FF01"


def test_external_entities_are_not_resolved(client, tmp_path):
    """XXE: a message must not be able to make the service read local files."""
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    doc = TEMPLATE.decode().replace(
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///{secret.as_posix()}">]>',
    ).replace("Invoice 2026-118", "&x;")

    resp = client.post("/api/payments/pain001", content=doc.encode(),
                       headers={"Content-Type": "application/xml"})

    assert resp.status_code == 400
    assert b"TOP-SECRET" not in resp.content
    assert etree.fromstring(resp.content).xpath("string(//s:StsRsnInf/s:Rsn/s:Cd)", namespaces=NS) == "FF01"
