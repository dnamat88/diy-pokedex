# diy-pokedex

A handheld Pokédex: the user points it at something, presses a button, and it shows and reads aloud the matching entry.

## Language

### Scanning

**Scan**:
One full cycle started by a Press: Capture, Recognition, Card on screen, Reading. It ends in a Match, a No match or a Scan failure.
_Avoid_: Lookup, Identify

**Subject**:
The physical thing pointed at during a Scan: a toy, a trading card, a drawing, a picture on a screen. A Scan recognises one Subject, the most prominent.
_Avoid_: Target, Object, Toy

**Capture**:
Taking a single picture with the camera during a Scan.
_Avoid_: Snapshot, Shot

**Frame**:
The picture produced by a Capture.
_Avoid_: Photo, Image, Snapshot

**Preview**:
What the camera sees, shown live under the Idle and No match screens so the user can aim (again). Its pictures are not Frames: they are never recognised, stored or sent anywhere.
_Avoid_: Viewfinder, Live view, Stream

**Recognition**:
Deciding which Species and Form the Subject in a Frame is.
_Avoid_: Detection, Identification, Classification

**Match**:
The outcome of a successful Recognition: a Species, plus a Form when it is not the Default Form.

**No match**:
The outcome of a Recognition that finds no Species in the Frame.

**Confidence**:
How sure a Recognition is of its Match. With the Embedding search it comes from the Margin and the Pick, not from the figure the model reports (which says 1 on wrong answers too); without it, from that figure.

**Uncertain match**:
A Match the Recognition is not sure of. With the Embedding search: the Pick named another Species than the search's first Form, or the Pick timed out. Without it: the model's Confidence is below the threshold. It is still a Match, never a No match: its Card is shown and read aloud, marked as uncertain.
_Avoid_: Weak match, Guess

**Embedding search**:
Ranking every Form in the Dex by how much its Reference looks like the Frame, done on the device. It compares embeddings: lists of numbers an online model makes from a picture, close for pictures that look alike. Only the Free preset has one.
_Avoid_: Retrieval, Vector search, Similarity search

**Margin**:
How far the Embedding search's first Form is ahead of the closest Form of another Species. At or above the threshold, the first Form is the Match and no Pick is asked.

**Pick**:
The model choosing which of a few numbered References (at most 8, each with its name) the Subject is, or none. Asked only when the Margin is below the threshold.
_Avoid_: Rerank, Vote

**Scan failure**:
A Scan that could not complete, such as no network, exhausted quota or a broken camera. Distinct from a No match: nothing was looked at, rather than nothing was found.
_Avoid_: Error

### Pokédex content

**Species**:
A kind of Pokémon, one per National Pokédex number. "Pokémon" is used only in user-facing text and the project name.
_Avoid_: Pokémon (in code and docs), Creature, Monster

**Form**:
A variant of a Species with its own look and name: regional, alternate, Mega and Gigantamax variants are Forms. Purely cosmetic variants (letters, wing patterns or costumes on the same Pokémon) are not Forms; they count as the Default Form.
_Avoid_: Variant, Version

**Default Form**:
The Form a Species has when no other Form applies.
_Avoid_: Base form, Normal form

**Entry**:
The Pokédex content for one Species or Form in one Language: name, Dex number, types, Description and Artwork. A Form's Entry carries the Form's own name and Artwork; when the Form has no Description of its own, it uses its Species' Description.
_Avoid_: Page, Profile, Record

**Dex number**:
A Species' national Pokédex number. All Forms of a Species share it.
_Avoid_: ID, Index

**Artwork**:
The official picture of a Species or Form shown on the Card.
_Avoid_: Sprite, Picture, Image

**Reference**:
A Form's Artwork on a white square, kept in the Dex with its embedding: what the Embedding search compares the Frame to, and what the model sees in a Pick.
_Avoid_: Gallery image, Template

**Card**:
An Entry as rendered on the screen.
_Avoid_: Page, View

**Description**:
The one official descriptive text chosen for an Entry.
_Avoid_: Flavor text, Bio, Lore

**Dex**:
The on-device copy of every Entry, built during setup. It never lives in the repo.
_Avoid_: Cache, Database, Local data

**Prefetch**:
Filling the Dex.
_Avoid_: Sync, Download

### Language and voice

**Language**:
One of the supported languages: English, French, Italian.
_Avoid_: Locale

**Active Language**:
The single Language currently used for both the Card and the Reading.

**Reading**:
Speaking an Entry's Description aloud.
_Avoid_: Voice line, Narration, TTS

**Voice**:
The synthetic voice used for Readings in one Language.
_Avoid_: Speaker, TTS

**Reading cache**:
The audio of completed Readings kept on the device, so a Reading heard before starts at once without its Voice. Apart from the Dex and disposable.
_Avoid_: Audio cache, Dex

### Button

**Gesture**:
A way of using the single button: Press, Hold or Long hold.
_Avoid_: Click, Tap

**Press**:
A short push of the button; starts a Scan.
_Avoid_: Click, Tap

**Hold**:
A sustained push of the button; switches the Active Language to the next one.
_Avoid_: Long press

**Long hold**:
A push held longer than a Hold; starts Shutdown.
_Avoid_: Long press

**Shutdown**:
Turning the device off cleanly.
_Avoid_: Power off, Halt
