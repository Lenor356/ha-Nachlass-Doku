# Hausbuch – Bauvorgabe

> Geschrieben für 0.1.0. Die Grundregeln gelten weiter. Was später dazukam oder anders wurde, steht im
> [Nachtrag](NACHTRAG.md), wie man prüft, unter [Prüfen](PRUEFEN.md).

Home-Assistant-Integration (Domain `hausbuch`), die eine Installation **nur liest** und daraus ein
verständliches Handbuch macht: was gibt es, wie läuft es, wo ist es programmiert, warum so.
Für beliebige HA-Nutzer, nicht für eine bestimmte Anlage. Mindestversion HA 2026.11.

## Unverhandelbar
1. Keine Aktion aufrufen außer der KI-Anfrage (`ai_task`). Nichts an der HA-Konfiguration ändern. Geschrieben wird nur
   über `homeassistant.helpers.storage.Store` (`.storage/hausbuch.*`) und beim Export als Antwort an den Browser.
2. Geheimnisse werden beim Einlesen entfernt, bevor etwas gespeichert, angezeigt oder an eine KI gegeben wird.
3. KI ist ab Werk aus. Ohne KI ist alles voll nutzbar.
4. Gründe („warum“) stammen nur aus Texten von Menschen. KI-Vorschläge heißen „KI-Vermutung“, bis der Nutzer bestätigt.
5. Nichts blockiert die Ereignisschleife: Dateizugriffe und schwere Rechnung im Executor, lange Läufe in kleinen
   Schritten, abbrechbar, nicht während des HA-Starts. Ein kaputtes Objekt bricht nie den ganzen Lauf ab, sondern
   landet in `coverage`.
6. Zugriffe auf interne HA-Strukturen (`raw_config`, `__config_file__`, `__line__`, `hass.data[...]`) stehen
   ausschließlich in `collect/ha_internals.py`, jeweils defensiv.
7. Keine zusätzlichen Python-Pakete (`requirements: []`), kein CDN, keine externen Aufrufe aus der Oberfläche.
8. Alle Texte Deutsch und Englisch, Sprache folgt HA. Alle WebSocket-Befehle nur für Admins.
9. Keine echten Namen, Adressen oder Daten irgendeiner realen Anlage im Repository, auch nicht in Tests.

## Dateien und Zuständigkeit
```
custom_components/hausbuch/
  __init__.py manifest.json const.py config_flow.py services.yaml(nicht nötig) icons.json   [A]
  strings.json translations/{de,en}.json                                                     [A]
  models.py runner.py store.py websocket.py panel.py export.py diagnostics.py                [A]
  collect/{__init__,ha_internals,redact,refs,registries,logic,dashboards}.py                 [A]
  analyse/{__init__,graph,chapters,findings,changes}.py                                      [A]
  explain/{__init__,engine,texts_de,texts_en,ai,validate}.py                                 [B]
  frontend/hausbuch-panel.js  frontend/assets/*                                              [C]
tests/collect tests/analyse tests/integration [A]   tests/explain [B]   tests/frontend [C]
README.md README.en.md hacs.json LICENSE THIRD_PARTY.md .github/workflows  [Hauptsitzung]
```
Niemand ändert Dateien eines anderen. Fehlt etwas an der Schnittstelle, Bedarf im Abschlussbericht melden.

## Datenmodell (JSON, Grundlage für alle)
```jsonc
Book = {
  "schema": 1,
  "meta": { "created": "ISO", "ha_version": "2026.12.3", "location": "Name", "language": "de",
            "complete": true, "duration_ms": 0, "ai_used": false,
            "counts": {"automation":0,"script":0,"scene":0,"helper":0,"device":0,"entity":0,"area":0,
                       "integration":0,"dashboard":0,"finding":0,"question":0} },
  "chapters": [ Chapter ], "objects": { "<object id>": ObjectLite }, "areas": [ Area ],
  "integrations": [ {"domain","name","entries","devices","entities","link"} ],
  "findings": [ Finding ], "questions": [ Question ], "changes": [ Change ], "coverage": [ Coverage ],
  "overview": Text | null        // Gesamtüberblick
}
// Objekt-ID: entity_id bei Automation, Skript, Szene, Helfer und Entität; "device:<id>", "dashboard:<url_path>",
// "ext:<art>:<wert>" für Ziele außerhalb von HA (mqtt, modbus, knx, http, pyscript, event …)
ObjectLite = { "id","kind","name","uid"/*stabiler Schlüssel*/,"area"/*id|null*/,"chapters":["ch id"],
  "state"/*nur on/off/unavailable bei Automation/Skript, sonst null*/,"disabled":false,
  "last_triggered":"ISO|null",
  "source": {"type":"ui|yaml|blueprint|integration|external","file":"packages/x.yaml|null","line":12|null,"blueprint":"…|null"},
  "link": "/config/automation/edit/…|null", "summary": "ein Satz|null", "hash":"sha256 kurz" }
ObjectFull = ObjectLite + { "description":"vom Nutzer|null","mode":"single|…|null","config":{geschwärzt},
  "yaml":"geschwärzter YAML-Text|null", "steps":[Step], "texts":[Text], "edges_out":[Edge],"edges_in":[Edge],
  "notes":[Note],"reasons":[Reason],"findings":["finding id"] }
Edge = { "from","to","type":"triggers|checks|controls|reads|calls|shows|contains","where":"actions[2].if[0]",
         "certainty":"sure|derived|dynamic" }
Step = { "phase":"trigger|condition|action","no":"1.2","depth":0,"text":"Satz","entities":["…"],"note":"…|null",
         "disabled":false,"code":"Rohtext falls nicht übersetzbar|null" }
Text = { "text":"…","origin":"rule|ai|owner","facts":["F1"] }
Reason = { "text","source":"ha_description|ha_note|yaml_comment|owner|ai_guess","stale":false,"date":"ISO|null" }
Note  = { "id","text","date","hash_at_writing","stale":false }
Chapter = { "id":"ch slug","title","icon":"mdi:…","color":"heating|light|security|energy|shade|media|garden|voice|system|other",
  "suggested_by":"category|package|cluster|name|owner|rest","objects":["…"],"areas":["…"],
  "summary":Text|null,"operation":[{"object","kind":"switch|dashboard|voice|button|automatic","text","link"}],
  "flow":{"nodes":[{"id","label","kind"}],"edges":[{"from","to","type"}]} /*höchstens 15 Knoten*/,
  "limits":["Hier endet die Sicht: …"], "open_questions":0 }
Area = { "id","name","floor","icon","link","devices":0,"objects":["…"] }
Finding = { "id"/*stabil*/,"rule","severity":"info|hint|warning","certainty":"high|medium|low","object","title","detail",
            "check":"Prüfschritt","ignored":false }
Question = { "id","object","text","kind":"reason|chapter|ai_guess","guess":"…|null" }
Change = { "type":"added|changed|removed|renamed","object","name","details":[{"label","old","new"}] }
Coverage = { "source","status":"ok|partial|missing","detail","count":0 }
```

## Verknüpfungen (refs.py) – der Kern
HAs eigene Verknüpfungen sind lückenhaft. Selbst erkennen: `entity_id` überall (Text, Liste, kommagetrennt),
`action: script.x` direkt, `script.turn_on` mit Ziel, Entitäten in Jinja (`states('…')`, `states.x.y`, `is_state`,
`state_attr`, `has_value`, Listen), Helfer als Schwellwert (`above`/`below`/`for`), Szenen, Geräte/Bereiche/Etagen/Labels
als Ziel, Blueprint-Eingaben, Dashboards-Karten, MQTT-Topics, `modbus`-Hub+Register, KNX-Adressen, `rest_command`,
`shell_command`, pyscript-Dienste, Ereignisnamen. Nur gegen bekannte Entitäten oder eindeutigen Kontext abgleichen,
damit Dienstnamen wie `light.turn_on` keine Entität werden. Zusammengesetzte Namen in Templates = `dynamic`.
Deaktivierte Schritte markieren.

## Direktlinks
UI-Automation `/config/automation/edit/<id>`, YAML `/config/automation/show/<entity_id>`; UI-Skript
`/config/script/edit/<unique_id>`, YAML `/config/script/show/<entity_id>`; Szene `/config/scene/edit/<id>`; Gerät
`/config/devices/device/<id>`; Bereich `/config/areas/area/<id>`; Integration `/config/integrations/integration/<domain>`;
Entität: Ereignis `hass-more-info` im Panel. Alle Teile URL-kodieren.

## Python-Schnittstellen zwischen A und B
```python
# explain/engine.py – rein, ohne hass, im Executor lauffähig, wirft nie
def explain_object(obj: dict, names: dict[str, str], language: str) -> dict:   # {"summary": str, "steps": [Step]}
def explain_chapter(chapter: dict, objects: dict[str, dict], names: dict[str, str], language: str) -> dict  # {"summary": Text}
def explain_house(book: dict, language: str) -> dict                             # Text
# explain/ai.py
async def async_enrich(hass, book, full_objects, *, entity_id, language, changed: set[str], progress, cancelled) -> dict
   # Stufen: Einzelteil → Kapitel → Haus. Rückgabe {"objects":{id:{"texts":[],"guess":str|None}},"chapters":{},"overview":Text|None,
   #   "stats":{"calls","rejected","failed"}}; schreibt nichts, ruft nur ai_task auf, höchstens 1 Anfrage gleichzeitig.
def estimate(book, full_objects, changed) -> dict   # {"calls":int,"chars":int,"tokens_estimate":int}
# collect/redact.py [A], von B vor jedem KI-Aufruf zusätzlich benutzt
def redact(value, *, level: "owner|public", context) -> value
class Pseudonymizer: to_public(text) / from_public(text)
```
`obj["config"]` ist die geschwärzte Rohkonfiguration mit `triggers|conditions|actions` bzw. `sequence`; alte
Schreibweisen (`trigger`, `platform`, `service`) kommen in echten Anlagen vor und müssen gehen.

## WebSocket (alle `require_admin`)
| Befehl | Eingabe | Antwort |
|---|---|---|
| `hausbuch/status` | – | `{running,phase,progress(0..1),last_run,last_error,ai:{enabled,entity_id,available},has_book}` |
| `hausbuch/subscribe` | – | dieselben Daten als Ereignisse |
| `hausbuch/run` | `{ai?:bool}` | `{started:bool,reason?}` |
| `hausbuch/cancel` | – | `{}` |
| `hausbuch/book` | – | `Book` (ohne `config`/`yaml`/`steps`) oder `null` |
| `hausbuch/object` | `{object_id}` | `ObjectFull` |
| `hausbuch/entities` | `{query?,area?,offset?,limit?≤200}` | `{total,items:[{id,name,area,platform,device,used_by:int,link}]}` |
| `hausbuch/note/save` | `{object_id,text}` (leer = löschen) | `{ok}` |
| `hausbuch/question/answer` | `{question_id,answer:"text|confirm|unknown|unimportant",text?}` | `{ok}` |
| `hausbuch/chapter/save` | `{chapter_id?,title?,icon?,color?,add?:[],remove?:[],delete?:bool}` | `{chapter_id}` |
| `hausbuch/finding/ignore` | `{finding_id,ignored,reason?}` | `{ok}` |
| `hausbuch/ai_estimate` | – | Ergebnis von `estimate` |
| `hausbuch/export` | `{format:"markdown|html",level:"owner|public"}` | `{filename,mime,content}` |

## Einrichtung
Config Flow mit einem Klick, keine Pflichtfelder, nur ein Eintrag. Optionen: Tag und Uhrzeit des Monatslaufs (Standard
1., 04:20), KI an/aus, KI-Entität (Auswahl `ai_task`), Schwärzung für KI (Standard „public“). Erster Lauf startet nach dem
Einrichten im Hintergrund, frühestens wenn HA vollständig gestartet ist. Entfernen räumt Panel, Zeitpläne und Store auf.
Neuladen und Entfernen funktionieren mehrfach hintereinander ohne Neustart.

## Oberfläche
Webkomponente `hausbuch-panel`, ein ES-Modul ohne Bauschritt, erhält `hass`, `narrow`, `route`, `panel`. Nutzt HA-Farbvariablen,
hell und dunkel, Handy bis 12-Zoll-Tablet quer. Ansichten: Start, Kapitel, Objekt, Räume, Nachschlagen, Befunde,
Änderungen, Suche. Adressen teilbar (`/hausbuch/chapter/<id>`). Alle Daten als Text einsetzen, nie als HTML.

## Zielgrößen
150 Automationen/Skripte und 4.000 Entitäten: Lauf ohne KI unter 10 s, keine Blockade der Schleife über 100 ms,
`hausbuch/book` unter 1,5 MB.

## Fremdcode
Nur MIT-Quellen, mit Vermerk in der Datei und Meldung im Abschlussbericht (Projekt, Datei, Copyright-Zeile).
