CREATE TABLE station_quotas (
    station TEXT NOT NULL REFERENCES collection_stations(code),
    local_date TEXT NOT NULL,
    booked INTEGER NOT NULL CHECK(booked>=0),
    PRIMARY KEY(station,local_date)
);

CREATE TABLE model_checkpoints (
    channel TEXT NOT NULL,
    slot TEXT NOT NULL,
    collected TEXT NOT NULL,
    digest TEXT NOT NULL,
    document TEXT NOT NULL,
    PRIMARY KEY(channel,slot)
);
