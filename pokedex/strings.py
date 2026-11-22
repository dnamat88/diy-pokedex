"""The UI string table: every word the screen shows, in each Language."""

from collections.abc import Mapping
from dataclasses import dataclass

from pokedex.language import Language
from pokedex.recognition import Cause


@dataclass(frozen=True)
class FailureText:
    """What a Scan failure screen says: the cause, and a hint on what to do."""

    cause: str
    hint: str


@dataclass(frozen=True)
class UiText:
    language_name: str
    starting: str
    recognition_online: str
    point_at: str
    press_to_scan: str
    hold_still: str
    looking: str
    press_to_scan_again: str
    loading_voice: str  # Card footer: the Reading waits for its Voice to load
    reading: str  # Card footer: the Reading is in progress
    form_unknown: str
    no_pokemon_found: str
    press_to_try_again: str
    release_for: str  # over the Hold overlay, above the next Language's name
    keep_holding: str  # over the Hold overlay, under the bar counting down to Shutdown
    turning_off: str
    failures: Mapping[Cause, FailureText]


PROJECT_NAME = "diy-pokedex"

STRINGS: dict[Language, UiText] = {
    Language.EN: UiText(
        language_name="English",
        starting="Starting…",
        recognition_online="Recognition by AI (online)",
        point_at="Point at a Pokémon",
        press_to_scan="Press to scan",
        hold_still="Hold still…",
        looking="Looking…",
        press_to_scan_again="Press to scan again",
        loading_voice="Loading voice…",
        reading="Reading…",
        form_unknown="Form unknown",
        no_pokemon_found="No Pokémon found",
        press_to_try_again="Press to try again",
        release_for="Release for",
        keep_holding="Keep holding to turn off",
        turning_off="Turning off…",
        failures={
            Cause.NETWORK: FailureText("No Wi-Fi", "Check the network"),
            Cause.QUOTA: FailureText("Daily limit reached", "Try again tomorrow"),
            Cause.KEY: FailureText("API key not accepted", "Run setup again"),
            Cause.CAMERA: FailureText("Camera problem", "Restart the device"),
            Cause.UNKNOWN: FailureText("Something went wrong", "Restart the device"),
        },
    ),
    Language.FR: UiText(
        language_name="Français",
        starting="Démarrage…",
        recognition_online="Reconnaissance par IA (en ligne)",
        point_at="Vise un Pokémon",
        press_to_scan="Appuie pour scanner",
        hold_still="Ne bouge pas…",
        looking="Recherche…",
        press_to_scan_again="Appuie pour rescanner",
        loading_voice="Chargement de la voix…",
        reading="Lecture…",
        form_unknown="Forme inconnue",
        no_pokemon_found="Aucun Pokémon trouvé",
        press_to_try_again="Appuie pour réessayer",
        release_for="Relâche pour",
        keep_holding="Maintiens pour éteindre",
        turning_off="Extinction…",
        failures={
            Cause.NETWORK: FailureText("Pas de Wi-Fi", "Vérifie le réseau"),
            Cause.QUOTA: FailureText("Limite du jour atteinte", "Réessaie demain"),
            Cause.KEY: FailureText("Clé API refusée", "Relance l’installation"),
            Cause.CAMERA: FailureText("Problème de caméra", "Redémarre l’appareil"),
            Cause.UNKNOWN: FailureText("Un problème est survenu", "Redémarre l’appareil"),
        },
    ),
    Language.IT: UiText(
        language_name="Italiano",
        starting="Avvio…",
        recognition_online="Riconoscimento con IA (online)",
        point_at="Inquadra un Pokémon",
        press_to_scan="Premi per scansionare",
        hold_still="Fermo…",
        looking="Cerco…",
        press_to_scan_again="Premi per una nuova scansione",
        loading_voice="Carico la voce…",
        reading="Lettura…",
        form_unknown="Forma sconosciuta",
        no_pokemon_found="Nessun Pokémon trovato",
        press_to_try_again="Premi per riprovare",
        release_for="Rilascia per",
        keep_holding="Tieni premuto per spegnere",
        turning_off="Spegnimento…",
        failures={
            Cause.NETWORK: FailureText("Niente Wi-Fi", "Controlla la rete"),
            Cause.QUOTA: FailureText("Limite giornaliero raggiunto", "Riprova domani"),
            Cause.KEY: FailureText("Chiave API rifiutata", "Rifai l’installazione"),
            Cause.CAMERA: FailureText("Problema fotocamera", "Riavvia il dispositivo"),
            Cause.UNKNOWN: FailureText("Qualcosa è andato storto", "Riavvia il dispositivo"),
        },
    ),
}
