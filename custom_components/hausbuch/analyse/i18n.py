"""Deutsche und englische Texte der Auswertung."""

from __future__ import annotations

from typing import Any

_TEXTS: dict[str, tuple[str, str]] = {
    "unknown_hub.title": (
        "„{object}“ benutzt die Modbus-Verbindung „{name}“, die es nicht gibt",
        "“{object}” uses the Modbus connection “{name}”, which does not exist",
    ),
    "unknown_hub.detail": (
        "In der gelesenen YAML-Konfiguration ist keine Verbindung mit diesem Namen angelegt. Der Aufruf schlägt dann fehl.",
        "The YAML configuration read here has no connection with this name. The call then fails.",
    ),
    "unknown_hub.check": (
        "Namen der Verbindung mit dem Abschnitt „modbus“ vergleichen.",
        "Compare the name with the “modbus” section.",
    ),
    "yaml.unclear": (
        "In der YAML-Konfiguration stehen {count} Einträge mit diesem Namen ({places}). Welcher hierher gehört, ist nicht sicher.",
        "The YAML configuration contains {count} entries with this name ({places}). Which one belongs here is not certain.",
    ),
    "cov.just_started": (
        "Home Assistant war beim Lesen gerade erst gestartet. Noch fehlende Werte ({count}) zählen deshalb nicht als Befund.",
        "Home Assistant had only just started. Values still missing ({count}) are therefore not counted as findings.",
    ),
    "source_down.group.setup.title": (
        "Bei der Integration „{object}“ läuft „{setup}“ zurzeit nicht, deshalb fehlen {count} benutzte Werte",
        "In the integration “{object}”, “{setup}” is not running, so {count} used values are missing",
    ),
    "source_down.group.setup.detail": ("{list}", "{list}"),
    "source_down.group.setup.check": (
        "Die Integration in Home Assistant öffnen, dort steht der Fehler. Ist das Gerät eingeschaltet?",
        "Open the integration in Home Assistant, the error is shown there. Is the device switched on?",
    ),
    "part.app.error": (
        "Sie meldet einen Fehler und läuft nicht.",
        "It reports an error and is not running.",
    ),
    "app_down.title": (
        "Die App „{object}“ meldet einen Fehler und läuft nicht",
        "The app “{object}” reports an error and is not running",
    ),
    "app_down.detail": (
        "Alles, was von ihr kommt, fehlt so lange. Die Ursache steht im Protokoll der App.",
        "Everything it provides is missing until then. The cause is in the log of the app.",
    ),
    "app_down.check": (
        "Protokoll der App lesen, dann neu starten.",
        "Read the log of the app, then restart it.",
    ),
    "source_down.title": (
        "„{name}“ fehlt, weil die Integration „{integration}“ nicht läuft",
        "“{name}” is missing because the integration “{integration}” is not running",
    ),
    "source_down.detail": ("„{name}“, benutzt von: {users}.", "“{name}”, used by: {users}."),
    "source_down.check": (
        "Die Integration in Home Assistant öffnen, dort steht der Fehler.",
        "Open the integration in Home Assistant, the error is shown there.",
    ),
    "source_down.group.title": (
        "Die Integration „{object}“ läuft zurzeit nicht, deshalb fehlen {count} benutzte Werte",
        "The integration “{object}” is not running, so {count} used values are missing",
    ),
    "source_down.group.detail": (
        "{list}",
        "{list}",
    ),
    "source_down.group.check": (
        "Die Integration in Home Assistant öffnen, dort steht der Fehler.",
        "Open the integration in Home Assistant, the error is shown there.",
    ),
    "idle_input.title": (
        "In „{object}“ ist „{name}“ eingetragen, wird aber nie ausgeführt",
        "“{object}” contains “{name}”, but it never runs",
    ),
    "idle_input.detail": (
        "Mit den jetzigen Einstellungen des Blueprints kommt dieser Schritt nie zum Zug.",
        "With the current settings of the blueprint this step is never reached.",
    ),
    "idle_input.check": (
        "Im Blueprint nachsehen, ob dafür noch ein Schalter eingeschaltet werden muss.",
        "Check the blueprint for an option that must be enabled.",
    ),
    "no_message.title": (
        "„{object}“ will eine Nachricht ohne Text schicken",
        "“{object}” tries to send a message without a text",
    ),
    "no_message.detail": (
        "Home Assistant lehnt so einen Aufruf mit einem Fehler ab, die Nachricht kommt also nie an.",
        "Home Assistant rejects such a call with an error, so the message never arrives.",
    ),
    "no_message.check": (
        "Im Schritt einen Nachrichtentext eintragen.",
        "Enter a message text in this step.",
    ),
    "no_effect.title": (
        "„{object}“ lässt sich bedienen, es reagiert aber nichts darauf",
        "“{object}” can be operated, but nothing reacts to it",
    ),
    "no_effect.detail": (
        "Er wird angezeigt, umgeschaltet oder ist für Sprachassistenten freigegeben, aber kein gelesener Ablauf wertet ihn aus.",
        "It is shown, switched or exposed to voice assistants, but no routine read here evaluates it.",
    ),
    "no_effect.check": (
        "Prüfen, ob ein Ablauf dafür fehlt oder abgeschafft wurde.",
        "Check whether a routine for it is missing or was removed.",
    ),
    "op.event": (
        "Taste oder Tag (Ereignis „{name}“) startet „{object}“",
        "Button or tag (event “{name}”) starts “{object}”",
    ),
    "energy": ("Energie-Dashboard", "Energy dashboard"),
    # Kapitel
    "rest": ("Sonstiges", "Miscellaneous"),
    "theme.heating": ("Heizung und Klima", "Heating and climate"),
    "theme.light": ("Licht", "Lighting"),
    "theme.security": ("Sicherheit", "Security"),
    "theme.energy": ("Energie", "Energy"),
    "theme.shade": ("Rollläden und Beschattung", "Blinds and shading"),
    "theme.media": ("Medien", "Media"),
    "theme.garden": ("Garten", "Garden"),
    "theme.voice": ("Sprachsteuerung", "Voice control"),
    "theme.system": ("System", "System"),
    # Integrationen und Apps
    "part.yes": ("ja", "yes"),
    "part.no": ("nein", "no"),
    "part.vendor": ("Laut Anbieter: {text}.", "According to the provider: {text}."),
    "part.type.device": ("Bindet einzelne Geräte an.", "Connects individual devices."),
    "part.type.hub": (
        "Bindet mehrere Geräte über eine Zentrale oder ein Netz an.",
        "Connects several devices through a hub or network.",
    ),
    "part.type.service": ("Bindet einen Dienst an.", "Connects a service."),
    "part.type.helper": ("Hilfsbaustein von Home Assistant.", "Helper of Home Assistant."),
    "part.type.system": ("Gehört zum Grundsystem.", "Part of the core system."),
    "part.type.virtual": (
        "Verweist auf eine andere Integration.",
        "Points to another integration.",
    ),
    "part.type.entity": ("Grundlage für Entitäten.", "Basis for entities."),
    "part.type.hardware": ("Beschreibt die Hardware des Rechners.", "Describes the hardware."),
    "part.reach.local": ("Arbeitet im Heimnetz.", "Works within the home network."),
    "part.reach.cloud": ("Braucht einen Dienst im Internet.", "Needs a service on the internet."),
    "part.reach.calculated": (
        "Spricht selbst mit keinem Gerät und keinem Dienst.",
        "Does not talk to any device or service itself.",
    ),
    "part.reach.assumed": (
        "Kennt den wirklichen Zustand der Geräte nicht, sondern nimmt ihn an.",
        "Does not know the real state of the devices but assumes it.",
    ),
    "part.provides": ("Liefert: {items}.", "Provides: {items}."),
    "part.provides_more": (
        "Liefert: {items} und {count} weitere Arten.",
        "Provides: {items} and {count} more kinds.",
    ),
    "part.used": (
        "Verwendungen in Abläufen, Helfern und Dashboards: {count}.",
        "Uses in routines, helpers and dashboards: {count}.",
    ),
    "part.unused": (
        "In Abläufen und Dashboards wurde keine Verwendung gefunden.",
        "No use was found in routines or dashboards.",
    ),
    "part.trouble": (
        "Achtung, zurzeit nicht in Betrieb: {count} von {total} Einrichtungen.",
        "Attention, currently not running: {count} of {total} setups.",
    ),
    "part.nothing": (
        "Home Assistant macht zu dieser Integration keine weiteren Angaben.",
        "Home Assistant provides no further details about this integration.",
    ),
    "part.state.loaded": ("läuft", "running"),
    "part.state.setup_error": ("Fehler beim Start", "failed to start"),
    "part.state.setup_retry": ("nicht erreichbar, neuer Versuch folgt", "not reachable, retrying"),
    "part.state.not_loaded": ("nicht geladen", "not loaded"),
    "part.state.migration_error": ("Fehler beim Umstellen", "migration failed"),
    "part.state.failed_unload": ("Fehler beim Beenden", "failed to unload"),
    "part.state.disabled": ("ausgeschaltet", "turned off"),
    "part.state.setup_in_progress": ("startet gerade", "starting"),
    "part.state.unload_in_progress": ("wird beendet", "stopping"),
    "part.app.on": ("Läuft zurzeit.", "Currently running."),
    "part.app.off": ("Läuft zurzeit nicht.", "Currently not running."),
    "part.app.boot_auto": ("Startet mit dem System.", "Starts with the system."),
    "part.app.boot_manual": ("Wird von Hand gestartet.", "Started by hand."),
    "part.app.page": ("Hat eine eigene Seite.", "Has its own page."),
    "part.app.related": ("Gehört vermutlich zu: {names}.", "Probably belongs to: {names}."),
    "part.right.homeassistant_api": ("darf Home Assistant steuern", "may control Home Assistant"),
    "part.right.hassio_api": (
        "darf das System abfragen oder verwalten",
        "may query or manage the system",
    ),
    "part.right.docker_api": ("Zugriff auf andere Container", "access to other containers"),
    "part.right.full_access": ("voller Zugriff auf den Rechner", "full access to the machine"),
    "part.right.host_network": ("direkt im Heimnetz", "directly on the home network"),
    "part.right.usb": ("USB-Geräte", "USB devices"),
    "part.right.uart": ("serielle Schnittstellen", "serial ports"),
    "part.right.gpio": ("GPIO-Anschlüsse", "GPIO pins"),
    "part.right.video": ("Videogeräte", "video devices"),
    "part.right.audio": ("Tonausgabe", "audio"),
    # Bedienung
    "op.dashboard.plain": (
        "Im Dashboard „{dashboard}“: {names}",
        "On dashboard “{dashboard}”: {names}",
    ),
    "op.dashboard": (
        "Im Dashboard „{dashboard}“, Ansicht „{view}“: {names}",
        "On dashboard “{dashboard}”, view “{view}”: {names}",
    ),
    "op.switch": ("Schalter „{name}“ in Home Assistant", "Switch “{name}” in Home Assistant"),
    "op.button": (
        "Taster oder Gerät „{name}“ löst „{object}“ aus",
        "Button or device “{name}” starts “{object}”",
    ),
    "op.number": ("Wert „{name}“ einstellen", "Set the value “{name}”"),
    "op.select": ("Auswahl „{name}“ umstellen", "Change the selection “{name}”"),
    "op.time": ("Zeit „{name}“ einstellen", "Set the time “{name}”"),
    "op.text": ("Text „{name}“ eintragen", "Enter the text “{name}”"),
    "op.press": ("Knopf „{name}“ in Home Assistant drücken", "Press “{name}” in Home Assistant"),
    "op.script": ("Skript „{name}“ von Hand starten", "Start the script “{name}” by hand"),
    "op.scene": ("Szene „{name}“ von Hand aktivieren", "Activate the scene “{name}” by hand"),
    "op.automatic.more": (
        "{count} weitere Automationen laufen von selbst",
        "{count} more automations run on their own",
    ),
    "op.voice": (
        "Sprachbefehl „{command}“ startet „{object}“",
        "Voice command “{command}” starts “{object}”",
    ),
    "op.automatic": ("„{object}“ läuft von selbst", "“{object}” runs on its own"),
    "op.tag": ("NFC-Tag startet „{object}“", "NFC tag starts “{object}”"),
    "more": ("und {count} weitere", "and {count} more"),
    # Grenzen
    "limit.prefix": ("Hier endet die Sicht: {what}", "The view ends here: {what}"),
    "limit.mqtt": (
        "MQTT-Topic {value}. Was dort sendet oder empfängt, weiß Home Assistant nicht.",
        "MQTT topic {value}. Home Assistant does not know who sends or receives there.",
    ),
    "limit.modbus": (
        "Modbus-Register {value}. Die Wirkung steht in der Anleitung des Geräts.",
        "Modbus register {value}. Its effect is described in the device manual.",
    ),
    "limit.knx": (
        "KNX-Gruppenadresse {value}. Direkte Verknüpfungen auf dem Bus stehen nur im ETS-Projekt.",
        "KNX group address {value}. Direct links on the bus are only in the ETS project.",
    ),
    "limit.http": (
        "Aufruf eines Dienstes im Netz ({value}).",
        "Call to a network service ({value}).",
    ),
    "limit.webhook": (
        "Ein Aufruf von außen über einen Webhook.",
        "A call from outside through a webhook.",
    ),
    "limit.shell": ("Systembefehl {value}.", "Shell command {value}."),
    "limit.pyscript": (
        "pyscript-Dienst {value} mit eigenem Programmcode.",
        "pyscript service {value} with its own code.",
    ),
    "limit.python_script": (
        "Python-Skript {value} mit eigenem Programmcode.",
        "Python script {value} with its own code.",
    ),
    "limit.event": (
        "Ereignis {value}. Sender oder Empfänger können außerhalb von Home Assistant liegen.",
        "Event {value}. Its sender or receiver may be outside Home Assistant.",
    ),
    "limit.addon": ("Add-on {value}.", "Add-on {value}."),
    "limit.dynamic": (
        "„{object}“ setzt Namen erst beim Ausführen zusammen ({value}).",
        "“{object}” builds names only at run time ({value}).",
    ),
    "limit.flow": (
        "Das Schaubild zeigt die {shown} wichtigsten von {total} Teilen.",
        "The diagram shows the {shown} most important of {total} parts.",
    ),
    "limit.scene": (
        "Szene „{object}“ kommt von einer Integration, ihr Inhalt ist nicht einsehbar.",
        "Scene “{object}” is provided by an integration, its content is not visible.",
    ),
    # Befunde: Titel, Erklärung, Prüfschritt
    "missing_entity.group.title": (
        "„{object}“ verweist auf {count} Dinge, die es nicht gibt",
        "“{object}” refers to {count} things that do not exist",
    ),
    "missing_entity.group.detail": ("{list}", "{list}"),
    "missing_entity.group.check": (
        "Öffnen und nachsehen, ob die Ziele umbenannt oder entfernt wurden.",
        "Open it and check whether the targets were renamed or removed.",
    ),
    "disabled_target.group.title": (
        "„{object}“ benutzt {count} abgeschaltete Entitäten",
        "“{object}” uses {count} disabled entities",
    ),
    "disabled_target.group.detail": ("{list}", "{list}"),
    "disabled_target.group.check": (
        "Unter Einstellungen → Geräte & Dienste → Entitäten nachsehen, ob das gewollt ist.",
        "Check under Settings → Devices & services → Entities whether this is intended.",
    ),
    "unavailable.group.title": (
        "„{object}“: {count} Werte sind nicht verfügbar",
        "“{object}”: {count} values are unavailable",
    ),
    "unavailable.group.detail": ("{list}", "{list}"),
    "unavailable.group.check": (
        "Strom, Batterie und Netzwerk des Geräts prüfen. Manche Geräte schlafen, etwa ein Wechselrichter bei Nacht.",
        "Check power, battery and network of the device. Some devices sleep, such as an inverter at night.",
    ),
    "missing_entity.title": (
        "„{object}“ verweist auf etwas, das es nicht gibt",
        "“{object}” refers to something that does not exist",
    ),
    "missing_entity.detail": (
        "{kind} {ref} ist in Home Assistant nicht vorhanden (Stelle: {where}).",
        "{kind} {ref} does not exist in Home Assistant (at {where}).",
    ),
    "missing_entity.check": (
        "Öffnen und nachsehen, ob das Ziel umbenannt oder entfernt wurde.",
        "Open it and check whether the target was renamed or removed.",
    ),
    "kind.entity": ("Die Entität", "The entity"),
    "kind.device": ("Das Gerät", "The device"),
    "kind.area": ("Der Bereich", "The area"),
    "kind.floor": ("Die Etage", "The floor"),
    "kind.label": ("Das Label", "The label"),
    "kind.script": ("Das Skript", "The script"),
    "kind.service": ("Die Aktion", "The action"),
    "disabled_target.title": (
        "„{object}“ benutzt eine abgeschaltete Entität",
        "“{object}” uses a disabled entity",
    ),
    "disabled_target.detail": (
        "{ref} ist in Home Assistant deaktiviert und liefert keine Werte.",
        "{ref} is disabled in Home Assistant and provides no values.",
    ),
    "disabled_target.check": (
        "Unter Einstellungen → Geräte & Dienste → Entitäten nachsehen, ob das gewollt ist.",
        "Check under Settings → Devices & services → Entities whether this is intended.",
    ),
    "long_wait.title": (
        "Wartezeit in „{object}“ übersteht keinen Neustart",
        "Waiting time in “{object}” does not survive a restart",
    ),
    "long_wait.detail": (
        "{kind} von {duration} ({where}) läuft nur im Arbeitsspeicher. Startet Home Assistant in dieser Zeit neu, ist sie verloren.",
        "{kind} of {duration} ({where}) runs in memory only. If Home Assistant restarts in the meantime, it is lost.",
    ),
    "long_wait.check": (
        "Überlegen, was passiert, wenn der Rest nie ausgeführt wird. Beim Neustart prüfen, ob etwas eingeschaltet bleibt.",
        "Consider what happens if the rest never runs. After a restart, check whether something stays on.",
    ),
    "long_hold.title": (
        "Haltezeit in „{object}“ übersteht keinen Neustart",
        "Holding time in “{object}” does not survive a restart",
    ),
    "long_hold.detail": (
        "Der Zustand muss {duration} anhalten ({where}). Startet Home Assistant in dieser Zeit neu, ist die bisherige Zeit verloren.",
        "The state has to last {duration} ({where}). If Home Assistant restarts in the meantime, the time so far is lost.",
    ),
    "long_hold.check": (
        "Überlegen, ob es schadet, wenn der Ablauf nach einem Neustart später oder gar nicht startet.",
        "Consider whether it matters if the routine starts late or not at all after a restart.",
    ),
    "place.triggers": ("Auslöser {no}", "trigger {no}"),
    "place.conditions": ("Bedingung {no}", "condition {no}"),
    "place.actions": ("Schritt {no}", "step {no}"),
    "place.views": ("Ansicht {no}", "view {no}"),
    "place.availability": ("Prüfung der Verfügbarkeit", "availability check"),
    "place.state": ("Berechnung des Werts", "calculation of the value"),
    "wait.delay": ("Eine Pause", "A delay"),
    "wait.wait": ("Ein Warten", "A wait"),
    "wait.for": ("Eine Haltezeit", "A holding time"),
    "timer_restore.title": (
        "Timer „{object}“ geht bei einem Neustart verloren",
        "Timer “{object}” is lost on restart",
    ),
    "timer_restore.detail": (
        "Die Wiederherstellung ist nicht eingeschaltet. Nach einem Neustart läuft der Timer nicht weiter.",
        "Restoring is not enabled. After a restart the timer does not continue.",
    ),
    "timer_restore.check": (
        "Im Helfer nachsehen, ob „Wiederherstellen“ gewünscht ist.",
        "Check in the helper whether “Restore” is wanted.",
    ),
    "unused_helper.title": (
        "Für „{object}“ wurde keine Verwendung gefunden",
        "No use was found for “{object}”",
    ),
    "unused_helper.detail": (
        "Weder Automationen, Skripte, Szenen, Dashboards noch andere gelesene Konfiguration nennen diesen Helfer. Er kann trotzdem gebraucht werden, etwa von einer App, einem Add-on oder von Hand.",
        "No automation, script, scene, dashboard or other configuration read here mentions this helper. It may still be needed, for example by an app, an add-on or by hand.",
    ),
    "unused_helper.check": (
        "Den Besitzer fragen oder eine Notiz ergänzen, wofür er da ist.",
        "Ask the owner or add a note about its purpose.",
    ),
    "opposite.title": (
        "„{object}“ und „{other}“ schalten gegensätzlich",
        "“{object}” and “{other}” switch in opposite directions",
    ),
    "opposite.detail": (
        "Beide reagieren auf denselben Auslöser ({trigger}); eine schaltet {ref} ein, die andere aus. Mit passenden Bedingungen kann das richtig sein.",
        "Both react to the same trigger ({trigger}); one turns {ref} on, the other off. With suitable conditions this can be correct.",
    ),
    "opposite.check": (
        "Die Bedingungen beider Abläufe vergleichen.",
        "Compare the conditions of both.",
    ),
    "disabled.title": ("„{object}“ ist ausgeschaltet", "“{object}” is turned off"),
    "disabled.detail": (
        "Diese Automation läuft zurzeit nicht. Ob das Absicht ist, steht nirgends.",
        "This automation is currently not running. Whether that is intended is not documented.",
    ),
    "disabled.check": (
        "Eine Notiz ergänzen, warum sie aus ist, zum Beispiel nur im Winter gebraucht.",
        "Add a note explaining why it is off, for example only needed in winter.",
    ),
    "never.title": ("„{object}“ hat noch nie ausgelöst", "“{object}” has never been triggered"),
    "never.detail": (
        "Home Assistant kennt keinen Auslösezeitpunkt. Das ist normal bei neuen oder seltenen Fällen wie Rauch oder Wasser.",
        "Home Assistant knows no trigger time. This is normal for new or rare cases such as smoke or water.",
    ),
    "never.check": (
        "Prüfen, ob der Auslöser überhaupt eintreten kann.",
        "Check whether the trigger can occur at all.",
    ),
    "broken.title": ("„{object}“ konnte nicht geladen werden", "“{object}” could not be loaded"),
    "broken.detail": (
        "Home Assistant hat diesen Ablauf wegen eines Fehlers in der Konfiguration abgelehnt. Er läuft nicht.",
        "Home Assistant rejected it because of an error in its configuration. It does not run.",
    ),
    "broken.check": (
        "Unter Einstellungen → System → Protokolle die Fehlermeldung lesen.",
        "Read the error message under Settings → System → Logs.",
    ),
    "unavailable.title": ("„{name}“ ist nicht verfügbar", "“{name}” is unavailable"),
    "unavailable.detail.now": (
        "{ref} war beim Erstellen des Hausbuchs nicht erreichbar. Benutzt wird es von: {users}.",
        "{ref} was not reachable when the house book was created. It is used by: {users}.",
    ),
    "unavailable.detail.since": (
        "{ref} ist seit mindestens {days} Tagen nicht erreichbar. Benutzt wird es von: {users}.",
        "{ref} has been unreachable for at least {days} days. It is used by: {users}.",
    ),
    "unavailable.detail.restored": (
        "{ref} steht noch in der Liste, wird aber von keiner Integration mehr geliefert. Benutzt wird es von: {users}.",
        "{ref} is still listed but no integration provides it any more. It is used by: {users}.",
    ),
    "unavailable.check": (
        "Batterie, Strom und Netzwerk des Geräts prüfen.",
        "Check the battery, power and network of the device.",
    ),
    "duration.hours": ("{value} Stunden", "{value} hours"),
    "duration.minutes": ("{value} Minuten", "{value} minutes"),
    # Fragen
    "question.reason": ("Warum gibt es „{name}“?", "Why does “{name}” exist?"),
    "question.guess": (
        "Stimmt diese Vermutung zu „{name}“?",
        "Is this guess about “{name}” correct?",
    ),
    "question.chapter": (
        "Zu welchem Thema gehören die Teile in „{name}“?",
        "Which topic do the parts in “{name}” belong to?",
    ),
    # Änderungen
    "change.name": ("Name", "Name"),
    "change.file": ("Fundort", "Location"),
    "change.area": ("Bereich", "Area"),
    "change.id": ("Kennung", "ID"),
    "change.state": ("Zustand", "State"),
    "change.more": ("Weitere Unterschiede", "Further differences"),
    # Abdeckung
    "cov.auto": (
        "wird von Home Assistant automatisch erzeugt",
        "is generated automatically by Home Assistant",
    ),
    "cov.strategy": (
        "Automatisch erzeugte Ansichten in: {names}",
        "Automatically generated views in: {names}",
    ),
    "cov.dashboard_error": ("nicht lesbar: {names}", "not readable: {names}"),
    "cov.no_config": (
        "{count} Objekte ohne lesbare Konfiguration",
        "{count} objects without readable configuration",
    ),
    "cov.object_errors": (
        "{count} Objekte konnten nicht ausgewertet werden: {names}",
        "{count} objects could not be analysed: {names}",
    ),
    "cov.yaml_missing": ("configuration.yaml nicht gefunden", "configuration.yaml not found"),
    "cov.yaml_error": (
        "YAML-Konfiguration nicht lesbar ({error}). Datei, Zeile und Kommentare fehlen teilweise.",
        "YAML configuration not readable ({error}). File, line and comments are partly missing.",
    ),
    "cov.external": (
        "Hat eine eigene Logik, die hier nicht gelesen wird.",
        "Has its own logic that is not read here.",
    ),
    "cov.pyscript": ("{count} Dateien mit Fehlern", "{count} files with errors"),
}

COVERAGE_NAMES: dict[str, tuple[str, str]] = {
    "states": ("Zustände", "States"),
    "entities": ("Entitäten", "Entities"),
    "devices": ("Geräte", "Devices"),
    "areas": ("Bereiche", "Areas"),
    "floors": ("Etagen", "Floors"),
    "labels": ("Labels", "Labels"),
    "integrations": ("Integrationen", "Integrations"),
    "services": ("Aktionen", "Actions"),
    "categories": ("Kategorien", "Categories"),
    "automation": ("Automationen", "Automations"),
    "script": ("Skripte", "Scripts"),
    "scene": ("Szenen", "Scenes"),
    "helper": ("Helfer", "Helpers"),
    "bindings": ("MQTT und Modbus", "MQTT and Modbus"),
    "dashboards": ("Dashboards", "Dashboards"),
    "yaml": ("YAML-Dateien", "YAML files"),
    "secrets": ("Geheimnisse", "Secrets"),
    "pyscript": ("pyscript", "pyscript"),
    "analysis": ("Auswertung", "Analysis"),
    "apps": ("Apps", "Apps"),
    "translations": ("Beschriftungen", "Translations"),
}


_COUNTED = frozenset({"count", "days", "shown", "total"})


def grouped(language: str, value: Any) -> str:
    """Anzahl mit Tausendertrennung der Sprache."""
    if not isinstance(value, int):
        return str(value)
    return f"{value:,}".replace(",", "." if language == "de" else ",")


def t(language: str, key: str, **values: Any) -> str:
    """Text in der gewünschten Sprache."""
    texts = _TEXTS.get(key)
    if texts is None:
        return key
    text = texts[0 if language == "de" else 1]
    for name in _COUNTED & values.keys():
        values[name] = grouped(language, values[name])
    return text.format(**values) if values else text


def coverage_name(language: str, source: str) -> str:
    """Lesbarer Name einer Quelle."""
    names = COVERAGE_NAMES.get(source)
    return names[0 if language == "de" else 1] if names else source
