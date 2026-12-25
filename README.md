# Hausbuch für Home Assistant

[English](README.en.md)

Hausbuch liest deine Home-Assistant-Installation und schreibt daraus ein Handbuch: **was** es gibt, **wie** es abläuft,
**wo** es programmiert ist und **warum** es so gebaut wurde. Gedacht für dich selbst in zwei Jahren und für jeden, der dein
Smart Home einmal übernehmen muss.

> **Frühe Testversion (0.7.2).** Läuft in Testinstallationen und in einem großen echten Haus mit über 4.000 Entitäten, aber noch
> nicht breit erprobt. Mach vor der Installation ein Backup. Was neu ist, steht unter [Änderungen](CHANGELOG.md).

![Übersicht mit dem Haus im Schnitt und den Themen](docs/images/startseite.webp)

*Alle Bilder zeigen ein erfundenes Musterhaus.*

## Was drinsteht
| Seite | Inhalt |
|---|---|
| **Übersicht** | Das Haus auf einen Blick, Themen, die fünf wichtigsten offenen Fragen, Befunde und Änderungen |
| **Notfall** | Was tun, wenn Home Assistant nicht mehr reagiert, wer hilft, wo die Sicherung liegt. Zum Ausdrucken |
| **Räume** | Was zu einem Raum gehört und was von anderswo hineinwirkt |
| **Automationen, Skripte, Helfer** | Jeder Ablauf und jeder berechnete Wert Schritt für Schritt in normaler Sprache |
| **Energie** | Jeder Wert des Energie-Dashboards bis zurück zum Messgerät |
| **YAML** | Was in Dateien statt in der Oberfläche angelegt ist, mit Datei und Zeile |
| **Technik** | Jede Integration und jede App: was sie macht, wie sie eingerichtet ist, wer sie benutzt |
| **Entitäten** | Nachschlagewerk mit Suche und Filtern |
| **Zugänge** | Wo Passwörter und Anmeldungen stehen, nie das Passwort selbst |
| **Befunde** | Zuerst, was gerade nicht funktioniert, dann mögliche Fallen, dann Aufräumtipps |
| **Änderungen** | Was seit dem letzten Lauf anders ist |

### Abläufe in normaler Sprache
Automationen, Skripte und Szenen werden Schritt für Schritt erklärt, ohne KI. Dazu gehören ein Schaubild, der Fundort mit
Direktlink in den Editor und der Grund, warum es den Ablauf gibt. Beschreibungen, Notizen und YAML-Kommentare liest das
Hausbuch mit. Fehlt ein Grund, fragt es dich und merkt sich die Antwort. Was es nicht sicher in Worte fassen kann, zeigt es
als Code, statt zu raten.

![Eine Automation mit Schaubild und Schritten](docs/images/ablauf.webp)

### Für den Notfall
Schritte, Adressen und den Stand der Sicherung füllt das Hausbuch aus. Acht Fragen kannst nur du beantworten, zum Beispiel
wer helfen kann und was ohne Home Assistant noch geht. Druck die Seite aus: Wenn die Technik streikt, ist sie am Bildschirm
nicht zu sehen.

![Notfallseite](docs/images/notfall.webp)

### Woher kommt dieser Wert?
![Energie-Seite mit der Herkunft eines Werts](docs/images/energie.webp)

### Und außerdem
- Fasst Zusammengehöriges zu Themen zusammen. Du kannst sie umbenennen und Teile verschieben.
- Findet Verknüpfungen, die Home Assistant selbst nicht meldet, etwa in Templates oder bei direkten Skriptaufrufen.
- Kennt keine feste Liste von Integrationen. Alle Angaben kommen aus Home Assistant selbst, neue erscheinen von allein.
- Liest jeden Monat neu und zeigt, was sich geändert hat.
- Druckansicht (PDF über den Browser), Markdown und eine HTML-Datei, die ohne Home Assistant funktioniert.
- Hell und dunkel, Deutsch und Englisch.

![Dunkle Ansicht](docs/images/dunkel.webp)

## Installation
Voraussetzung: Home Assistant 2026.11 oder neuer.

### Über den Marketplace
1. Im Marketplace die Seite **Benutzerdefinierte Repositorys** öffnen und **Über einen GitHub-Link hinzufügen** wählen.
2. Link `https://github.com/Lenor356/ha-Nachlass-Doku` eintragen, Typ **Integration**.
3. **Hausbuch** öffnen und **Installieren**. Falls Home Assistant danach einen Neustart verlangt, neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Hausbuch**. Es gibt nichts auszufüllen.
5. Links in der Seitenleiste **Hausbuch** öffnen. Der erste Lauf startet von selbst.
6. Unter **Notfall** die acht Fragen beantworten und die Seite ausdrucken.

### Von Hand
1. ZIP von GitHub laden und entpacken.
2. Darin den Ordner `custom_components/hausbuch` nach `/config/custom_components/hausbuch` kopieren.
3. Home Assistant neu starten, dann weiter mit Schritt 4 oben.

Sichtbar ist das Hausbuch nur für Administratoren.

### Nach einem Update
Home Assistant neu starten. Das Hausbuch zeigt zuerst noch das alte Buch und liest etwa 15 Minuten nach dem Start von selbst
neu, weil sich dann alle Geräte gemeldet haben. Wann genau, steht oben auf der Seite. Eigene Texte bleiben erhalten.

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
- Lange Rechnungen in Templates erscheinen als Code statt als Satz.
- Es nutzt interne Strukturen von Home Assistant. Nach großen Updates kann eine Anpassung nötig sein.
- Tablets, Companion-App und Safari sind noch nicht ausgiebig getestet.

## Entfernen
Integration löschen, dann im Marketplace deinstallieren. Deine Notizen, Gründe und Themen bleiben erhalten und sind nach
erneuter Einrichtung wieder da. Ganz löschen: vorher im Hausbuch unter **Eigene Texte**.

## Mitentwickeln
Aufbau und Schnittstellen stehen in [Bauvorgabe](docs/entwicklung/BAUVORGABE.md) und
[Nachtrag](docs/entwicklung/NACHTRAG.md), Tests und Bilder in [Prüfen](docs/entwicklung/PRUEFEN.md).

## Fehler melden
Unter [Issues](https://github.com/Lenor356/ha-Nachlass-Doku/issues), am besten mit HA-Version und einem Beispiel ohne private
Daten.

## Lizenz
[MIT](LICENSE). Vorbilder und Fremdcode stehen in [THIRD_PARTY.md](THIRD_PARTY.md).
