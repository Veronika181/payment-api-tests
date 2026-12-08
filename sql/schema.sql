-- Model database of a small bank (Demo Bank). Amounts are stored in euro cents.

CREATE TABLE accounts (
    iban          TEXT PRIMARY KEY,
    owner_name    TEXT    NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0),
    blocked       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE payments (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    end_to_end_id    TEXT    NOT NULL,
    scheme           TEXT    NOT NULL CHECK (scheme IN ('SCT', 'SCT_INST')),
    debtor_iban      TEXT    NOT NULL,
    creditor_iban    TEXT    NOT NULL,
    creditor_name    TEXT    NOT NULL,
    amount_cents     INTEGER NOT NULL,
    currency         TEXT    NOT NULL,
    status           TEXT    NOT NULL,          -- ACSC, ACCP or RJCT (ISO 20022 transaction status)
    reason_code      TEXT,                      -- ISO 20022 status reason, only for RJCT
    remittance_info  TEXT,
    created_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- An accepted payment must not be booked twice: duplicates are rejected with AM05.
CREATE UNIQUE INDEX ux_payments_accepted_e2e
    ON payments (debtor_iban, end_to_end_id) WHERE status <> 'RJCT';
