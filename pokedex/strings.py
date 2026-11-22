"""The UI string table: every word the screen shows, in each Language."""

from dataclasses import dataclass

from pokedex.language import Language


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
    ),
}
