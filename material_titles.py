"""Deterministic fictional titles that retain the generator's material identity."""
import re

MATERIAL_COUNT = 50_000

SUBJECTS = {
    "Fiction": ("Letter", "Garden", "Inheritance", "Promise", "Homecoming"),
    "Mystery": ("Witness", "Suspect", "Alibi", "Clue", "Detective"),
    "Science Fiction": ("Signal", "Colony", "Satellite", "Planet", "Transmission"),
    "Fantasy": ("Kingdom", "Spell", "Crown", "Dragon", "Oracle"),
    "History": ("Archives", "Frontier", "Settlement", "Footprint", "Chronicle"),
    "Biography": ("Year", "Portrait", "Life", "Journey", "Memoir"),
    "Science": ("Ecosystem", "Climate", "Watershed", "Habitat", "Landscape"),
    "Technology": ("Network", "Machine", "Circuit", "Design", "System"),
    "Education": ("Classroom", "Lesson", "Library", "Curriculum", "Workshop"),
    "Drama": ("Reunion", "Crossing", "Farewell", "Conversation", "Return"),
    "Comedy": ("Rehearsal", "Mix-Up", "Party", "Parade", "Performance"),
    "Documentary": ("Expedition", "Season", "River", "Community", "Trail"),
}
TITLE_CONNECTORS = {
    "Fiction": " of ", "Mystery": " at ", "Science Fiction": " from ",
    "Fantasy": " of ", "History": " of ", "Biography": " of ",
    "Science": " of ", "Technology": ": ", "Education": ": ",
    "Drama": " at ", "Comedy": " at ", "Documentary": ": ",
}
ADJECTIVES = (
    "Hidden", "Forgotten", "Unexpected", "Changing", "Familiar", "New", "First",
    "Last", "Distant", "Quiet", "Unfinished", "Unseen", "Lost", "Second",
    "Remarkable", "Surprising", "Secret", "Unlikely", "Long", "Rare",
)
PLACE_NAMES = (
    "Alder", "Ash", "Birch", "Cedar", "Clover", "Copper", "Coral", "Cypress",
    "Elm", "Fern", "Fox", "Hazel", "Juniper", "Laurel", "Maple", "Meadow",
    "Mist", "Oak", "Pine", "Quartz", "River", "Silver", "Stone", "Summit", "Willow",
)
PLACES = (
    "Bay", "Bluff", "Bridge", "Canyon", "Cliffs", "Coast", "Creek", "Crossing",
    "Dunes", "Falls", "Fields", "Glen", "Harbor", "Heights", "Hollow", "Island",
    "Lake", "Pass", "Ridge", "Valley",
)
LEGACY_TITLE = re.compile(r"Library Material ([0-9]{5})")


def fictional_title(seed_number, genre):
    # A reversible permutation spreads nearby seed numbers across the vocabulary.
    number = ((seed_number - 1) * 7919 + 1729) % MATERIAL_COUNT
    number, place = divmod(number, len(PLACES))
    number, place_name = divmod(number, len(PLACE_NAMES))
    adjective, subject = divmod(number, len(SUBJECTS[genre]))
    subject_phrase = f"The {ADJECTIVES[adjective]} {SUBJECTS[genre][subject]}"
    setting = f"{PLACE_NAMES[place_name]} {PLACES[place]}"
    return subject_phrase + TITLE_CONNECTORS[genre] + setting


def seed_number_for_title(title, genre):
    legacy = LEGACY_TITLE.fullmatch(title)
    if legacy:
        seed_number = int(legacy[1])
        return seed_number if 1 <= seed_number <= MATERIAL_COUNT else None

    if genre not in SUBJECTS:
        return None
    connector = re.escape(TITLE_CONNECTORS[genre])
    match = re.fullmatch(rf"The (\w+) ([\w-]+){connector}(\w+) (\w+)", title)
    if not match:
        return None
    adjective, subject, place_name, place = match.groups()
    try:
        number = ADJECTIVES.index(adjective)
        number = number * len(SUBJECTS[genre]) + SUBJECTS[genre].index(subject)
        number = number * len(PLACE_NAMES) + PLACE_NAMES.index(place_name)
        number = number * len(PLACES) + PLACES.index(place)
    except ValueError:
        return None
    inverse = pow(7919, -1, MATERIAL_COUNT)
    return ((number - 1729) * inverse) % MATERIAL_COUNT + 1

