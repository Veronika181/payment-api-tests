# Test cases

Written in the shape used by Jira Xray (*Test* issues with preconditions, steps and expected result),
so they could be imported as Manual tests and linked to the automated ones.
Accounts come from [`sql/seed.sql`](../sql/seed.sql) and are looked up with the queries in
[`sql/test_data_queries.sql`](../sql/test_data_queries.sql).

| Key | Title | Rule | Automated test |
|---|---|---|---|
| PAY-1 | SCT is accepted and the debtor is debited | R11 | `test_payments_api.py::test_sct_is_accepted_and_debits_the_debtor` |
| PAY-2 | SCT Inst is settled immediately | R11 | `test_payments_api.py::test_instant_payment_is_settled_immediately` |
| PAY-3 | Instant limit – boundary values | R6 | `test_payments_api.py::test_instant_limit_boundary` |
| PAY-4 | Invalid amounts are rejected | R2 | `test_payments_api.py::test_invalid_amount_is_rejected_with_am12` |
| PAY-5 | Non-EUR currency is rejected | R1 | `test_payments_api.py::test_non_euro_currency_is_rejected_with_am03` |
| PAY-6 | Wrong creditor IBAN is rejected | R3 | `test_payments_api.py::test_invalid_creditor_iban_is_rejected_with_ac03` |
| PAY-7 | Blocked account is not debited | R5 | `test_payments_api.py::test_blocked_account_is_rejected_with_ac06_and_not_debited` |
| PAY-8 | Insufficient funds | R8 | `test_payments_api.py::test_insufficient_funds_is_rejected_with_am04` |
| PAY-9 | Duplicate EndToEndId is booked only once | R7 | `test_payments_api.py::test_duplicate_end_to_end_id_is_rejected_and_not_booked_twice` |
| PAY-10 | pain.001 batch is accepted | R9, R11 | `test_pain001.py::test_valid_batch_is_accepted` |
| PAY-11 | One bad transaction gives PART | R11 | `test_pain001.py::test_one_bad_transaction_gives_partially_accepted` |
| PAY-12 | Message breaking the XSD is rejected | R9 | `test_pain001.py::test_message_breaking_the_schema_is_rejected_with_ff01` |
| PAY-13 | Wrong NbOfTxs is rejected | R10 | `test_pain001.py::test_wrong_number_of_transactions_is_rejected_with_am18` |
| PAY-14 | XXE in pain.001 is refused | R13 | `test_pain001.py::test_external_entities_are_not_resolved` |
| PAY-15 | Payment status over SOAP | – | `test_soap.py::test_status_of_accepted_payment` |
| PAY-16 | SOAP fault for unknown payment | – | `test_soap.py::test_bad_requests_return_soap_fault` |
| PAY-17 | Accepted payment publishes one event | R12 | `test_events.py::test_accepted_payment_publishes_one_event` |
| PAY-18 | No booking without an event | R12 | `test_events.py::test_payment_is_not_booked_when_event_cannot_be_published` |
| PAY-19 | Event arrives in a real Kafka topic | R12 | `test_events.py::test_event_arrives_in_kafka` (CI) |

---

### PAY-3 Instant limit – boundary values

**Precondition:** an active account with at least 100 000.01 EUR
(`active_account_with_balance`, `min_cents = 10000001`).

| # | Step | Data | Expected result |
|---|---|---|---|
| 1 | `POST /api/payments` with `scheme = SCT_INST` | amount `99999.99` | 201, status `ACSC` |
| 2 | Repeat on a fresh database | amount `100000.00` | 201, status `ACSC` – the limit itself is allowed |
| 3 | Repeat on a fresh database | amount `100000.01` | 422, status `RJCT`, reason `AM02` |
| 4 | Same as step 3 with `scheme = SCT` | amount `100000.01` | 201, status `ACCP` – the limit applies to instant payments only |

### PAY-9 Duplicate EndToEndId is booked only once

**Precondition:** an active account with at least 20.00 EUR. Note its balance with SQL.

| # | Step | Data | Expected result |
|---|---|---|---|
| 1 | `POST /api/payments` | EndToEndId `E2E-DUP-1`, amount `10.00` | 201, `ACCP` |
| 2 | Send exactly the same request again | | 422, `RJCT`, reason `AM05` |
| 3 | `SELECT balance_cents FROM accounts WHERE iban = :debtor` | | Balance is lower by 1000 cents, not 2000 |
| 4 | Check the topic `payments.accepted` | | Exactly one event with key `E2E-DUP-1` |

### PAY-11 One bad transaction gives PART

**Precondition:** [`tests/data/pain001_two_tx.xml`](../tests/data/pain001_two_tx.xml).

| # | Step | Data | Expected result |
|---|---|---|---|
| 1 | Change the IBAN of the 2nd transaction | `NL92ABNA0417164300` (wrong check digits) | The file is still valid against the XSD |
| 2 | `POST /api/payments/pain001` | | 200, pacs.002 |
| 3 | XPath `//GrpSts` | | `PART` |
| 4 | XPath `//TxInfAndSts[OrgnlEndToEndId='E2E-XML-0001']/TxSts` | | `ACCP` |
| 5 | XPath `//TxInfAndSts[OrgnlEndToEndId='E2E-XML-0002']/StsRsnInf/Rsn/Cd` | | `AC03` |

### PAY-15 Payment status over SOAP

**Precondition:** a payment with EndToEndId `E2E-SOAP-OK`, amount 250.00 EUR, exists.

| # | Step | Data | Expected result |
|---|---|---|---|
| 1 | Import `GET /soap/PaymentStatusService?wsdl` into SoapUI | | Operation `GetPaymentStatus` is generated |
| 2 | Send `GetPaymentStatusRequest` | EndToEndId `E2E-SOAP-OK` | HTTP 200, `text/xml` |
| 3 | XPath Match `//ps:Status` | | `ACCP` |
| 4 | XPath Match `//ps:Amount` | | `250.00` |
| 5 | Send with EndToEndId `E2E-DOES-NOT-EXIST` | | HTTP 500, `soap:Fault`, faultstring `Payment not found` |

### PAY-18 No booking without an event

**Precondition:** the Kafka broker is not reachable (the test uses a publisher that always fails).

| # | Step | Data | Expected result |
|---|---|---|---|
| 1 | `POST /api/payments` | valid SCT | HTTP 500 |
| 2 | Read the debtor's balance with SQL | | Unchanged |
| 3 | `booked_total_for_account` | | 0 – the booking was rolled back with the failed publish |
