# Test plan – Demo Bank payment service

## Scope

| In scope | Out of scope |
|---|---|
| SEPA Credit Transfer (SCT) and SCT Inst over REST/JSON | Real clearing (STEP2, TIPS, RT1), settlement between banks |
| ISO 20022 pain.001 → pacs.002 over HTTP | Other ISO 20022 messages (camt, pacs.008), SWIFT MT |
| SOAP status service (WSDL contract) | Authentication, signing (e.g. PSD2 SCA), encryption |
| Events published to Kafka | Consumers of the events, performance under load |
| Data integrity in the database (SQL) | UI |

## Rules under test

The service is a **simulated model** written for this project, not a real bank's system.
Its rules follow the SEPA rulebooks and ISO 20022 codes where they apply; rules marked *bank rule* are
configurable choices of the model bank.

| ID | Rule | Reason code |
|---|---|---|
| R1 | Only EUR | AM03 |
| R2 | Amount > 0 with at most 2 decimals; in XML also ≤ 999 999 999.99 | AM12 / FF01 |
| R3 | Debtor and creditor IBAN pass the mod 97 check and country length | AC02 / AC03 |
| R4 | BIC is optional; if sent, it must have the ISO 9362 format | RC01 |
| R5 | The debtor must be an account of this bank, not blocked | AC02 / AC06 |
| R6 | *Bank rule:* SCT Inst up to 100 000.00 EUR (inclusive) | AM02 |
| R7 | One EndToEndId per debtor is booked at most once; a rejected one may be retried | AM05 |
| R8 | The balance never goes below zero | AM04 |
| R9 | pain.001 must be valid against the XSD | FF01 |
| R10 | `NbOfTxs` must match the number of transactions | AM18 |
| R11 | SCT is answered `ACCP`, SCT Inst `ACSC`; a batch with some rejections is `PART` | – |
| R12 | An accepted payment publishes exactly one event; no event means no booking | – |
| R13 | XML with a DOCTYPE is refused (XXE protection) | FF01 / SOAP Fault |

## Techniques

* **Equivalence partitioning and boundary values** – amount (0, 0.01, 2 vs 3 decimals), instant limit
  (99 999.99 / 100 000.00 / 100 000.01), text lengths 35/70/140.
* **Decision table** – the order of checks when several rules fail (e.g. a blocked account with too little money gives AC06).
* **State-based** – the same EndToEndId sent twice; rejected then corrected.
* **Contract testing** – XSD for pain.001, WSDL for SOAP, the JSON shape of the event.
* **Database checks** – balances and booked totals read with SQL, not only from the API.
* **Mutation check** – faults were planted in the service by hand (limit `>=` instead of `>`, missing
  duplicate check, ignored blocked flag, 3 decimals allowed); each made at least one test fail.

## Entry and exit criteria

* Entry: the service starts, the database is seeded, the XSD and WSDL load.
* Exit: all tests in CI pass, including the Kafka job; every rule R1–R13 has at least one automated test
  ([test cases](test-cases.md)).

## Defects found while writing the tests

| ID | Found by | Description | Status |
|---|---|---|---|
| D1 | `test_external_entities_are_not_resolved` | A pain.001 with a DOCTYPE and an undefined entity made XSD validation fail with an internal error, so the service answered HTTP 500 instead of rejecting the message with FF01. | Fixed: XML with a DOCTYPE is refused before validation. |
