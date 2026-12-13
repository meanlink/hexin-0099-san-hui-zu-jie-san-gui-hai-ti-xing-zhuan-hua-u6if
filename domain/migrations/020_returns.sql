CREATE TABLE return_receipts (
    loan TEXT NOT NULL REFERENCES umbrella_loans(code),
    revision INTEGER NOT NULL CHECK(revision>0),
    receipt TEXT NOT NULL UNIQUE,
    station TEXT NOT NULL REFERENCES collection_stations(code),
    returned TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY(loan, revision)
);

CREATE TABLE credit_offers (
    loan TEXT PRIMARY KEY REFERENCES umbrella_loans(code),
    ticket TEXT NOT NULL UNIQUE,
    station TEXT NOT NULL REFERENCES collection_stations(code),
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK(cents BETWEEN 1 AND 1000),
    CHECK(valid_until>valid_from)
);
