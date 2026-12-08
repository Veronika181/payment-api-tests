"""SOAP 1.1 PaymentStatusService: the WSDL can be imported into SoapUI; these tests do the same checks."""
import pytest
from lxml import etree

from .conftest import payment

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS = {"soap": SOAP, "ps": "urn:demobank:payments:status:v1",
      "wsdl": "http://schemas.xmlsoap.org/wsdl/"}
URL = "/soap/PaymentStatusService"


def envelope(end_to_end_id: str | None) -> bytes:
    inner = "" if end_to_end_id is None else f"<ps:EndToEndId>{end_to_end_id}</ps:EndToEndId>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="{SOAP}" xmlns:ps="urn:demobank:payments:status:v1">
  <soapenv:Header/>
  <soapenv:Body><ps:GetPaymentStatusRequest>{inner}</ps:GetPaymentStatusRequest></soapenv:Body>
</soapenv:Envelope>""".encode()


def call(client, body: bytes):
    resp = client.post(URL, content=body, headers={
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": "urn:demobank:payments:status:v1:GetPaymentStatus",
    })
    return resp, etree.fromstring(resp.content)


def test_wsdl_describes_the_operation(client):
    resp = client.get(URL, params={"wsdl": ""})
    wsdl = etree.fromstring(resp.content)

    assert resp.status_code == 200
    assert wsdl.xpath("//wsdl:portType/wsdl:operation/@name", namespaces=NS) == ["GetPaymentStatus"]
    assert wsdl.xpath("string(//wsdl:service/@name)", namespaces=NS) == "PaymentStatusService"


@pytest.mark.smoke
def test_status_of_accepted_payment(client, sql):
    debtor = sql("active_account_with_balance", min_cents=25000)["iban"]
    client.post("/api/payments", json=payment(debtor, endToEndId="E2E-SOAP-OK", amount="250.00"))

    resp, xml = call(client, envelope("E2E-SOAP-OK"))

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/xml")
    r = "//soap:Body/ps:GetPaymentStatusResponse"
    assert xml.xpath(f"string({r}/ps:EndToEndId)", namespaces=NS) == "E2E-SOAP-OK"
    assert xml.xpath(f"string({r}/ps:Status)", namespaces=NS) == "ACCP"
    assert xml.xpath(f"string({r}/ps:ReasonCode)", namespaces=NS) == ""
    assert xml.xpath(f"number({r}/ps:Amount)", namespaces=NS) == 250.0
    assert xml.xpath(f"string({r}/ps:Currency)", namespaces=NS) == "EUR"


def test_status_of_rejected_payment_has_reason(client, sql):
    debtor = sql("blocked_account")["iban"]
    client.post("/api/payments", json=payment(debtor, endToEndId="E2E-SOAP-RJCT"))

    _, xml = call(client, envelope("E2E-SOAP-RJCT"))

    assert xml.xpath("string(//ps:Status)", namespaces=NS) == "RJCT"
    assert xml.xpath("string(//ps:ReasonCode)", namespaces=NS) == "AC06"


@pytest.mark.parametrize("body, message", [
    (envelope("E2E-DOES-NOT-EXIST"), "Payment not found"),
    (envelope(None), "EndToEndId is required"),
    (b"<soapenv:Envelope", "Request is not well-formed XML"),
    (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "E2E">]>' + envelope("&e;").split(b"?>", 1)[1],
     "Request is not well-formed XML"),  # DOCTYPE/entities are refused
])
def test_bad_requests_return_soap_fault(client, body, message):
    resp, xml = call(client, body)

    assert resp.status_code == 500  # SOAP 1.1 sends faults with HTTP 500
    assert xml.xpath("string(//soap:Fault/faultcode)", namespaces=NS) == "soap:Client"
    assert xml.xpath("string(//soap:Fault/faultstring)", namespaces=NS) == message
