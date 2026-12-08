-- Queries used to FIND test data instead of hard-coding it in the tests.
-- Each query is named with "-- name: <name>" and returns one row.

-- name: active_account_with_balance
-- An active account that can afford a payment of :min_cents.
SELECT iban, balance_cents
FROM accounts
WHERE blocked = 0 AND balance_cents >= :min_cents
ORDER BY balance_cents
LIMIT 1;

-- name: account_without_funds
-- An active account that cannot afford even 0.01 EUR.
SELECT iban, balance_cents
FROM accounts
WHERE blocked = 0 AND balance_cents = 0
LIMIT 1;

-- name: blocked_account
SELECT iban, balance_cents
FROM accounts
WHERE blocked = 1
LIMIT 1;

-- name: account_without_payments
-- An active account with money that has never sent a payment: a clean starting point.
SELECT a.iban, a.balance_cents
FROM accounts a
LEFT JOIN payments p ON p.debtor_iban = a.iban
WHERE a.blocked = 0 AND a.balance_cents > 0 AND p.id IS NULL
ORDER BY a.balance_cents DESC
LIMIT 1;

-- name: booked_total_for_account
-- Sum of everything an account has successfully sent.
SELECT COALESCE(SUM(amount_cents), 0) AS total_cents
FROM payments
WHERE debtor_iban = :iban AND status IN ('ACSC', 'ACCP');
