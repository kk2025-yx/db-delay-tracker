"""Stations to collect (EVA number -> name)."""

STATIONS = {
    "8000249": "Memmingen",
    "8000057": "Buchloe",
    "8000195": "Kaufering",
    "8000013": "Augsburg Hbf",
    "8000659": "Messe Augsburg",
    "8000261": "München Hbf",
}

# Optional filter on the API side, per station (EVA number -> transport types).
# Stations that are not listed here are collected completely.
# München Hbf: leave out the Munich S-Bahn (type CITY_TRAIN), which is about two thirds
# of all trains there and not part of the analysis.
# The API supports exactly these values for this filter:
#   HIGH_SPEED_TRAIN, INTERCITY_TRAIN, INTER_REGIONAL_TRAIN, REGIONAL_TRAIN, CITY_TRAIN
TRANSPORT_TYPES = {
    "8000261": [
        "HIGH_SPEED_TRAIN", "INTERCITY_TRAIN", "INTER_REGIONAL_TRAIN", "REGIONAL_TRAIN",
    ],
}
