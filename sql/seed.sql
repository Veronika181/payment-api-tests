-- Fictional customers of Demo Bank. IBANs have valid check digits but do not belong to real people.

INSERT INTO accounts (iban, owner_name, balance_cents, blocked) VALUES
    ('CZ5401000000001111111111', 'Jana Nováková',      2500000,  0),  --  25 000.00 EUR
    ('CZ5103000000002222222222', 'Petr Svoboda',      15000000,  0),  -- 150 000.00 EUR
    ('CZ7006000000003333333333', 'Eva Dvořáková',            0,  0),  --       0.00 EUR
    ('CZ6708000000004444444444', 'Tomáš Černý',          50000,  1),  --     500.00 EUR, blocked
    ('SK4009000000005555555555', 'Lucia Horváthová',    120000,  0),  --   1 200.00 EUR
    ('SK3711000000006666666666', 'Martin Kováč',      99999900,  0);  -- 999 999.00 EUR
