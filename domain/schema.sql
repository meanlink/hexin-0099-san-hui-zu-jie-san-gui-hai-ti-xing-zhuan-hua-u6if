CREATE TABLE collection_stations (
    code TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    opens INTEGER NOT NULL CHECK(opens BETWEEN 0 AND 1439),
    closes INTEGER NOT NULL CHECK(closes BETWEEN 0 AND 1439),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1,
    CHECK(opens<>closes)
);

CREATE TABLE umbrella_loans (
    code TEXT PRIMARY KEY,
    borrower TEXT NOT NULL,
    umbrella TEXT NOT NULL,
    pickup_station TEXT NOT NULL REFERENCES collection_stations(code),
    checkout TEXT NOT NULL,
    due TEXT NOT NULL,
    CHECK (due>checkout),
    UNIQUE(umbrella,checkout)
);

CREATE INDEX borrower_loans ON umbrella_loans(borrower,checkout);

CREATE TABLE contact_grants (
    borrower TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    effective TEXT NOT NULL,
    expires TEXT,
    channel TEXT,
    quiet_from INTEGER,
    quiet_to INTEGER,
    signed_by TEXT NOT NULL UNIQUE,
    PRIMARY KEY(borrower, revision),
    CHECK (
      (channel IN ('sms','email') AND expires>effective
       AND quiet_from BETWEEN 0 AND 1439 AND quiet_to BETWEEN 0 AND 1439 AND quiet_from<>quiet_to)
      OR (channel IS NULL AND expires IS NULL AND quiet_from IS NULL AND quiet_to IS NULL)
    )
);

CREATE TABLE rack_holds (
    reference TEXT PRIMARY KEY,
    station TEXT NOT NULL REFERENCES collection_stations(code),
    from_at TEXT NOT NULL,
    until_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    CHECK(until_at>from_at)
);

CREATE INDEX rack_hold_by_time ON rack_holds(station,from_at,until_at);
