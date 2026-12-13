CREATE TABLE reminder_deliveries (
    code TEXT PRIMARY KEY,
    loan TEXT NOT NULL REFERENCES umbrella_loans(code),
    borrower TEXT NOT NULL,
    grant_revision INTEGER NOT NULL,
    station TEXT NOT NULL REFERENCES collection_stations(code),
    station_revision INTEGER NOT NULL,
    channel TEXT NOT NULL CHECK(channel IN ('sms','email')),
    template TEXT NOT NULL CHECK(template IN ('return','credit')),
    planned TEXT NOT NULL,
    expected_click REAL NOT NULL CHECK(expected_click BETWEEN 0 AND 1),
    expected_conversion REAL NOT NULL CHECK(expected_conversion BETWEEN 0 AND 1),
    model_digest TEXT NOT NULL,
    UNIQUE(loan,planned),
    FOREIGN KEY(borrower,grant_revision) REFERENCES contact_grants(borrower,revision)
);

CREATE TABLE exposure_events (
    code TEXT PRIMARY KEY,
    reminder TEXT NOT NULL UNIQUE REFERENCES reminder_deliveries(code),
    happened TEXT NOT NULL
);

CREATE TABLE click_events (
    code TEXT PRIMARY KEY,
    reminder TEXT NOT NULL REFERENCES reminder_deliveries(code),
    happened TEXT NOT NULL
);

CREATE INDEX delivery_by_loan ON reminder_deliveries(loan,planned);
CREATE INDEX clicks_by_reminder ON click_events(reminder,happened,code);
