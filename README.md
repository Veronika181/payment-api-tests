# Payment API tests – SEPA, ISO 20022, SOAP, Kafka

[![tests](https://github.com/Veronika181/payment-api-tests/actions/workflows/tests.yml/badge.svg)](https://github.com/Veronika181/payment-api-tests/actions/workflows/tests.yml)

![pytest run: 92 passed, 1 skipped (the Kafka test runs in CI)](docs/images/test-run.png)

Automated tests for a **simulated** bank payment service: SEPA credit transfers and instant payments
sent as JSON, as ISO 20022 XML and checked over SOAP, with every accepted payment published to Kafka.

The service in [`service/`](service) is a small model written for this project so there is something
realistic to test. Its rules follow the SEPA rulebooks and ISO 20022 reason codes where they apply;
it is not a real bank's system and the accounts in it are made up.

## What is tested

| Area | How | Examples |
|---|---|---|
| **REST/JSON** | pytest + httpx | SCT → `ACCP`, SCT Inst → `ACSC`, instant limit 99 999.99 / 100 000.00 / 100 000.01 |
| **Business rules** | ISO 20022 reason codes | AM03 currency, AM12 amount, AC02/AC03 IBAN, RC01 BIC, AC06 blocked, AM04 funds, AM05 duplicate |
| **ISO 20022 XML** | XSD validation + XPath asserts | pain.001 in, pacs.002 out; `PART` when one transaction fails; FF01, AM18 |
| **SOAP** | WSDL contract + XPath (as in SoapUI) | `GetPaymentStatus`, SOAP Faults |
| **Kafka** | real broker in GitHub Actions | the event arrives in `payments.accepted` with the right key and amount |
| **Database** | SQL | balances, booked totals, no booking when the event cannot be published |
| **Security** | XXE | a pain.001 with an external entity is refused |

Test data is not hard-coded: tests ask the database for what they need
(*"an active account with at least 100 000.01 EUR"*) with the named queries in
[`sql/test_data_queries.sql`](sql/test_data_queries.sql).

🧭 [Test strategy (risks, levels, release criteria)](docs/test-strategy.md) · 📄 [Test plan](docs/test-plan.md) · 📋 [Test cases (Xray style)](docs/test-cases.md)

## Found while testing

A pain.001 with a `DOCTYPE` and an undefined entity crashed the XSD validation and the service answered
**HTTP 500** instead of rejecting the message with **FF01**. It is fixed, and the test
`test_external_entities_are_not_resolved` keeps it fixed. Details in the [test plan](docs/test-plan.md#defects-found-while-writing-the-tests).

To check that the tests can actually catch bugs, four faults were planted in the service one at a time
(limit `>=` instead of `>`, no duplicate check, blocked flag ignored, three decimals allowed).
Every one of them made at least one test fail.

## Run it

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows;  source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt

pytest -m "not kafka"                                   # everything except the real Kafka test
pytest -m "not kafka" --html=reports/report.html --self-contained-html
pytest -m smoke                                         # the quick ones
```

CI runs the same two jobs in GitHub Actions ([`tests.yml`](.github/workflows/tests.yml)) and in GitLab CI
([`.gitlab-ci.yml`](.gitlab-ci.yml), JUnit results in the merge request).
The Kafka test runs in CI against a Kafka container. With your own broker:
`KAFKA_BOOTSTRAP_SERVERS=localhost:9092 pytest -m kafka`.

Start the service to try it by hand or from SoapUI / Postman:

```bash
uvicorn service.main:app --reload
# REST:  POST http://localhost:8000/api/payments          (Swagger UI at /docs)
# XML:   POST http://localhost:8000/api/payments/pain001  (body: tests/data/pain001_two_tx.xml)
# SOAP:  WSDL at http://localhost:8000/soap/PaymentStatusService?wsdl  -> import into SoapUI
```

## Project structure

```
service/        the simulated payment service (FastAPI, lxml, SQLite)
schemas/        simplified pain.001.001.09 XSD, WSDL of the SOAP status service
sql/            schema, seed accounts, named queries for test data
tests/          pytest tests, tests/data/ holds the sample pain.001
docs/           test strategy, test plan and test cases
.github/        CI: API/XML/SOAP job with HTML report, Kafka job with a broker
.gitlab-ci.yml  the same pipeline for GitLab CI
```

## Notes

* The XSD is a **simplified** subset of pain.001.001.09 with SEPA restrictions, not the official schema.
* The 100 000 EUR instant limit is a configurable rule of the model bank, not a scheme rule.
* SCT is answered `ACCP` (accepted, settled later), SCT Inst `ACSC` (settled), as in pacs.002.

## License

MIT
