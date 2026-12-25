# Hausbuch für Home Assistant

[English](README.en.md)

Hausbuch liest deine Home-Assistant-Installation und schreibt daraus ein Handbuch: **was** es gibt, **wie** es abläuft,
**wo** es programmiert ist und **warum** es so gebaut wurde. Gedacht für dich selbst in zwei Jahren und für jeden, der dein
Smart Home einmal übernehmen muss.

> **Frühe Testversion (0.7.0).** Geprüft in Testinstallationen mit erfundenen Daten, noch nicht breit in echten Häusern.
> Mach vor der Installation ein Backup.

![Startseite](docs/images/startseite.webp)

## Was es kann
- Erklärt Automationen, Skripte und Szenen Schritt für Schritt in normaler Sprache, ohne KI.
- Zeigt Datei und Zeile oder öffnet per Direktlink den Editor in Home Assistant.
- Findet Verknüpfungen, die Home Assistant selbst nicht meldet, etwa in Templates oder bei direkten Skriptaufrufen.
- Fasst Zusammengehöriges zu Themen zusammen. Du kannst sie umbenennen und Teile verschieben.
- Fragt dich nach Gründen und merkt sich deine Antworten und Notizen.
- Beschreibt auf der Seite **Technik** jede Integration und jede App: was sie macht, wie sie eingerichtet ist, was sie
  steuert und welche Automationen, Skripte und Dashboards sie benutzen. Die Angaben kommen aus Home Assistant selbst, ohne
  Liste bekannter Integrationen. Neue erscheinen deshalb von allein.
- **Notfallseite:** Was tun, wenn Home Assistant nicht mehr läuft, wer kann helfen, wo liegt die Sicherung. Schritte und Adressen
  füllt das Hausbuch aus, den Rest trägst du ein. Zum Ausdrucken gedacht.
- Zeigt auf der Seite **Zugänge**, wo Passwörter und Anmeldungen stehen (Datei, Zeile, Integration, Konto), aber nie das
  Passwort selbst. Eigene Einträge wie „Router: Umschlag im Tresor“ lassen sich ergänzen.
- Sucht über alles und filtert nach Art, Zustand, Fundort, „ohne Begründung“ und „mit Befund“.
- Meldet Auffälligkeiten wie fehlende Entitäten oder lange Wartezeiten, die einen Neustart nicht überstehen.
- Erstellt das Buch jeden Monat neu und zeigt, was sich geändert hat.
- Druckansicht (PDF über den Browser), Markdown und eine HTML-Datei, die ohne Home Assistant funktioniert.
- Deutsch und Englisch.

![Themenseite](docs/images/thema.webp)

## Installation
Voraussetzung: Home Assistant 2026.11 oder neuer.

### Über den Marketplace
1. Im Marketplace die Seite **Benutzerdefinierte Repositorys** öffnen und **Über einen GitHub-Link hinzufügen** wählen.
2. Link `https://github.com/Lenor356/ha-Nachlass-Doku` eintragen, Typ **Integration**.
3. **Hausbuch** öffnen und **Installieren**. Falls Home Assistant danach einen Neustart verlangt, neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Hausbuch**. Es gibt nichts auszufüllen.
5. Links in der Seitenleiste **Hausbuch** öffnen. Der erste Lauf startet von selbst.

### Von Hand
1. ZIP von GitHub laden und entpacken.
2. Darin den Ordner `custom_components/hausbuch` nach `/config/custom_components/hausbuch` kopieren.
3. Home Assistant neu starten, dann weiter mit Schritt 4 oben.

Sichtbar ist das Hausbuch nur für Administratoren.

## Sicherheit und Datenschutz
- **Nur lesend.** Hausbuch schaltet nichts und ändert deine Konfiguration nicht. Es speichert nur eigene Dateien
  (`.storage/hausbuch.*`).
- **Geheimnisse werden beim Einlesen entfernt**: Werte aus `secrets.yaml`, Passwortfelder, Tokens, Webhook-Kennungen und
  bekannte Muster in Texten. Das ist gründlich, aber keine Garantie. Ein von Hand eingetipptes Passwort, das wie ein
  Alltagswort aussieht, kann stehen bleiben.
- **Die eigene Export- und Druckfassung nennt die Fundorte der Zugänge**, die Fassung zum Weitergeben nicht. Eigene Notizen
  und Einträge speichert das Hausbuch im Klartext: Schreib dort keine Passwörter hinein.
- **Vor dem Weitergeben gegenlesen.** Die Fassung zum Weitergeben ersetzt Personen, Räume und Netzwerkadressen, die Home
  Assistant kennt. Gerätenamen und deine eigenen Texte bleiben lesbar.
- Ohne eingeschaltete KI verlässt nichts dein Haus.

## KI (optional, ab Werk aus)
Unter **Einstellungen → Geräte & Dienste → Hausbuch → Konfigurieren** kannst du eine KI wählen, die du in Home Assistant
schon eingerichtet hast (AI Task), lokal oder in der Cloud. Sie fasst Abläufe, Themen und das ganze Haus zusammen.
- Jeder Satz muss auf Fakten aus deiner Anlage verweisen, sonst wird er verworfen. Falsch kombinierte Fakten erkennt die
  Prüfung nicht immer.
- Vermutete Gründe heißen „KI-Vermutung“, bis du sie bestätigst.
- Der Monatslauf benutzt die KI dann ebenfalls. Bei Cloud-Anbietern kostet das je nach Größe der Anlage Geld; das Hausbuch
  zeigt die geschätzte Menge vorher an.

## Grenzen
- Logik außerhalb von Home Assistant bleibt unsichtbar, zum Beispiel KNX-Direktverknüpfungen, Node-RED oder Einstellungen in
  Geräten. Das Hausbuch zeigt an, wo seine Sicht endet.
- Zu Integrationen und Apps steht nur das im Buch, was Home Assistant darüber weiß. Was eine App im Inneren tut, gehört nicht
  dazu. Werte aus dem Anmeldeteil, die nicht erkennbar harmlos sind, erscheinen nur mit ihrem Feldnamen.
- Komplizierte Templates erscheinen als Code statt als Satz.
- Es nutzt interne Strukturen von Home Assistant. Nach großen Updates kann eine Anpassung nötig sein.
- Tablets, Companion-App und Safari sind noch nicht ausgiebig getestet.

## Entfernen
Integration löschen, dann im Marketplace deinstallieren. Deine Notizen, Gründe und Themen bleiben erhalten und sind nach
erneuter Einrichtung wieder da. Ganz löschen: vorher im Hausbuch unter **Eigene Texte**.

## Fehler melden
Unter [Issues](https://github.com/Lenor356/ha-Nachlass-Doku/issues), am besten mit HA-Version und einem Beispiel ohne private
Daten.

## Lizenz
[MIT](LICENSE). Vorbilder und Fremdcode stehen in [THIRD_PARTY.md](THIRD_PARTY.md).
