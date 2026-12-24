# Nachtrag zur Bauvorgabe (nach der ersten Prüfung)

## Gründe und Fragen
- `Reason` erhält `id` und `editable` (true nur bei `source: "owner"`).
- Neu: `hausbuch/reason/save` `{object_id, reason_id?, text}` → `{ok}`. Leerer Text löscht; war es die Antwort auf eine
  Frage, ist die Frage danach wieder offen.
- `Book.closed_questions: [Question + {"answer":"unknown|unimportant"}]`; neu: `hausbuch/question/reopen`
  `{question_id}` → `{ok}`.

## Gleichzeitige Bearbeitung
- `status` und alle Status-Ereignisse enthalten `revision` (Zahl, steigt bei jeder gespeicherten Änderung und jedem neuen
  Buch). Ändert sie sich, lädt die Oberfläche das Buch nach; ein offener Entwurf bleibt erhalten.
- `note/save` und `reason/save` nehmen optional `expected` (der zuletzt gesehene Text, leer = keiner). Weicht der
  gespeicherte Text ab: `{ok:false, reason:"conflict", current:"…"}`, nichts wird überschrieben.
- Speicherfehler: `{ok:false, reason:"storage"}`.

## Eigene Texte beim Entfernen
- Entfernen der Integration löscht Buch und Verlauf, behält aber Notizen, Gründe, Kapitelzuordnungen und ausgeblendete
  Befunde (`.storage/hausbuch.user`). Beim erneuten Hinzufügen sind sie wieder da.
- Neu: `hausbuch/userdata/delete` `{confirm:true}` → `{ok}` löscht sie bewusst; Oberfläche fragt deutlich nach.
- `Book.orphans: [{id,name_hint,texts:[…]}]`: Notizen ohne zugehöriges Objekt; `hausbuch/orphan/assign`
  `{orphan_id, object_id}` → `{ok}`, `hausbuch/orphan/delete` `{orphan_id}` → `{ok}`.

## Sprache
- Neue Option `language`: `auto` (Systemsprache; nicht Deutsch → Englisch), `de`, `en`. Buch, Oberfläche und
  Seitenleistentitel verwenden dieselbe Sprache: Die Oberfläche richtet sich nach `status.language`, nicht nach dem Benutzer.

## Status zusätzlich
`language`, `revision`, `next_run`, `ai: {enabled, entity_id, available, level, monthly}`.

## Bedienung
- `operation` nennt auch von Hand startbare Skripte, alle Helferarten und bei vielen Automationen eine Sammelzeile;
  `kind` zusätzlich `number|select|time|text|script`.
- Statische Dateien: Kennung aus Prüfsumme aller Dateien unter `frontend/`.
