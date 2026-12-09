# Test strategy – Demo Bank payment service

How the payment service is tested and why, written as it would be for a team that takes over the service.
The [test plan](test-plan.md) lists the rules R1–R13 and the techniques; the
[test cases](test-cases.md) give the steps. This document decides **what to test first, at which level,
where and when**, and when the service is good enough to release.

The service is a **simulated model** written for this project. The risks and decisions below are the ones
a real payment service would have, applied to this model.

## 1. Quality goals

1. **No money is lost or created.** Every booking matches exactly one accepted payment; balances never go
   below zero; one EndToEndId is booked at most once.
2. **Every rejection is explainable.** A rejected payment has the correct ISO 20022 reason code, so the
   payer's bank and the support team know what to fix.
3. **Contracts do not break.** The JSON API, the pain.001 XSD, the pacs.002 answer, the SOAP WSDL and the
   Kafka event keep their shape, because other systems depend on them.
4. **Other systems hear about every payment.** An accepted payment always produces its event; no event
   means no booking.
5. **Hostile input is refused safely.** Broken or malicious XML is answered with a rejection, never with
   an internal error.

## 2. Risk analysis

Risk = likelihood × impact, each from 1 (low) to 3 (high). The score decides the order and depth of testing.

| ID | Risk | Likelihood | Impact | Score | Rules | How it is covered |
|---|---|---|---|---|---|---|
| RK1 | A payment is booked twice (retry, duplicate file) | 2 | 3 | **6** | R7 | State-based tests: same EndToEndId twice, rejected then retried; SQL check of the balance |
| RK2 | Money leaves the account but the event is not published | 2 | 3 | **6** | R12 | Publisher that always fails; SQL check that the booking was rolled back; real Kafka in CI |
| RK3 | The instant limit is applied wrongly (off-by-one) | 2 | 3 | **6** | R6 | Boundary values 99 999.99 / 100 000.00 / 100 000.01, SCT vs SCT Inst |
| RK4 | A blocked account or one without funds is debited | 1 | 3 | 3 | R5, R8 | Decision table for several failing rules; SQL check that nothing was booked |
| RK5 | A wrong IBAN or BIC is accepted, the payment comes back later | 2 | 2 | 4 | R3, R4 | Mod 97 and country-length unit tests, invalid IBANs through the API |
| RK6 | Malicious XML (XXE) reads files or crashes the service | 2 | 3 | **6** | R13 | XXE test; found defect D1 |
| RK7 | A change in the XSD, WSDL or event breaks a consumer | 2 | 2 | 4 | R9, R11 | Contract tests: XSD validation of input and output, XPath on pacs.002 and SOAP, exact event shape |
| RK8 | A batch is accepted although some transactions fail, or the reverse | 2 | 2 | 4 | R10, R11 | `PART` test, `NbOfTxs` mismatch |
| RK9 | Wrong reason code, rejection cannot be explained | 2 | 1 | 2 | R1–R10 | Every rejection test asserts the exact code |
| RK10 | Slow answers under load | 2 | 2 | 4 | – | **Not covered yet** – see section 8 |

Score 6 risks are tested on at least two levels (API + SQL, API + Kafka) and their tests are never skipped or marked as expected to fail.

## 3. Test levels

| Level | What | Tools | Share |
|---|---|---|---|
| Unit | IBAN mod 97, BIC format, amount parsing | pytest | small, fast |
| Component / API | The service with its database, through REST, XML and SOAP; the publisher replaced by an in-memory one | pytest, FastAPI TestClient, lxml | **most of the tests** |
| Integration | The service with a real Kafka broker | pytest, Kafka container in CI | one test per event flow |
| Database | Balances and booked totals read with SQL, not trusted from the API | SQLite, named queries | inside the API tests |
| Manual / exploratory | New message variants, SoapUI checks, what the automation does not cover yet | SoapUI, Postman, [test cases](test-cases.md) | before each new feature |

Most checks run at the API level: it is fast, it does not depend on a UI, and it still goes through the whole
service including the database. The real broker is used only where the integration itself is the risk.

## 4. Test data

* The database is created fresh for every test from [`sql/seed.sql`](../sql/seed.sql), so tests never
  depend on each other or on their order.
* Tests do not hard-code accounts. They ask for what they need with the named queries in
  [`sql/test_data_queries.sql`](../sql/test_data_queries.sql) (*an active account with at least
  100 000.01 EUR*, *a blocked account*). When the seed data changes, the tests still find a fitting account.
* All IBANs are made up or are published example IBANs; no real personal data.

## 5. Environments and pipeline

| When | What runs | Where | Goal |
|---|---|---|---|
| While writing code | `pytest -m smoke`, then the touched file | locally | answer in seconds |
| Every push and merge request | everything except Kafka, with an HTML and JUnit report | CI (GitHub Actions, GitLab CI) | nothing is merged red |
| Every push and merge request | the Kafka test against a real broker | CI, Kafka service container | the integration still works |

The same tests run in [GitHub Actions](../.github/workflows/tests.yml) and in
[GitLab CI](../.gitlab-ci.yml); a red job blocks the merge.

## 6. Entry and exit criteria

**Start testing a change when:** the service starts, the database is seeded, the XSD and WSDL load,
and the change has acceptance criteria (rule ID and reason code).

**Release when:**
* all CI jobs are green, including Kafka;
* every rule R1–R13 has at least one passing automated test;
* every score 6 risk has passing tests on at least two levels (e.g. API + SQL, API + Kafka);
* no open defect of severity Critical or High;
* defects of lower severity are known, written down and accepted by the product owner.

## 7. Defects

| Severity | Meaning in this service | Example |
|---|---|---|
| Critical | money lost, created or booked twice; data leak | duplicate booking, XXE reading files |
| High | a valid payment is rejected or an invalid one accepted; a contract breaks | wrong instant limit, missing event |
| Medium | wrong reason code or status, the payment itself is handled correctly | AM02 instead of AM12 |
| Low | texts, logging, documentation | typo in a SOAP fault message |

Every defect gets an automated test that fails before the fix and passes after it, so it cannot come back
(see D1 in the [test plan](test-plan.md#defects-found-while-writing-the-tests)).

## 8. Not covered yet, and what would come next

| Gap | Why it matters | Next step |
|---|---|---|
| Performance (RK10) | SCT Inst must answer within seconds | k6 load test of `POST /api/payments` with a threshold on p95 |
| Authentication, PSD2 SCA | not modelled in the service | out of scope for the model |
| Other ISO 20022 messages (camt.053, pacs.008) | real banks exchange them | extend the XSD and add contract tests |
| Event consumers | the event is checked, its use is not | consumer contract test |
| Checks after a deploy | the tests run against the service in-process, not against a deployed instance | let the smoke tests take a base URL and run them after each deploy |

## 9. Metrics

* Pass rate and duration of each CI job (JUnit report).
* Coverage of rules: every rule R1–R13 mapped to tests in [test cases](test-cases.md).
* Strength of the tests: faults planted by hand (mutation check) must make at least one test fail –
  all four did.
* Defects found by the tests before release vs. after release.
