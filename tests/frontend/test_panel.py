"""Verhalten der Oberfläche in Chromium: python3 tests/frontend/test_panel.py (oder pytest)."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright
from shots import serve

IN = "window.panel.shadowRoot"
CONTRAST = """()=>{const root=window.panel.shadowRoot,cv=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
const rgb=c=>{cv.clearRect(0,0,1,1);cv.fillStyle=c;cv.fillRect(0,0,1,1);const d=cv.getImageData(0,0,1,1).data;return[d[0],d[1],d[2],d[3]/255]};
const lum=c=>{const f=c.slice(0,3).map(x=>{x/=255;return x<=.03928?x/12.92:((x+.055)/1.055)**2.4});return .2126*f[0]+.7152*f[1]+.0722*f[2]};
const over=(a,b)=>[0,1,2].map(i=>a[i]*a[3]+b[i]*(1-a[3]));
const bg=e=>{const l=[];for(let n=e;n;n=n.parentElement||(n.getRootNode().host)){const c=rgb(getComputedStyle(n).backgroundColor);if(c[3]>0){l.push(c);if(c[3]>=.999)break}}let b=[255,255,255];l.reverse().forEach(c=>{b=over(c,b)});return b};
const bad=[];for(const e of root.querySelectorAll('main *, header *')){if(e.closest('svg,.map,[hidden]')||!e.offsetParent||e.disabled||e.closest(':disabled'))continue;
const t=[...e.childNodes].filter(n=>n.nodeType===3&&n.data.trim()).map(n=>n.data.trim()).join(' ');if(!t)continue;const s=getComputedStyle(e),b=bg(e),f=over(rgb(s.color),b);
const a=lum(f),c=lum(b),r=(Math.max(a,c)+.05)/(Math.min(a,c)+.05);if(r<4.5)bad.push([t.slice(0,40),e.className,Math.round(r*100)/100])}return bad.slice(0,8)}"""


def page_has(page_for, view, selector, count):
    page = page_for(f"path={view}")
    page.wait_for_selector(".flow .node")
    found = page.locator(selector).count()
    page.close()
    return found == count


def extra(page_for):
    """Gleichzeitige Bearbeitung, Neustart, eigene Texte, Leseposition, Sprache."""
    # Grund ändern, Konflikt, beide zusammenführen, löschen
    page = page_for("path=/object/automation.flur_licht")
    why = page.locator(".sec-why")
    why.get_by_role("button", name="Bearbeiten").click()
    area = why.locator("textarea")
    area.press("End")
    area.type(" Neu.")
    page.evaluate(
        "()=>{window.full['automation.flur_licht'].reasons[0].text='Fremde Fassung';window.bump()}"
    )
    page.wait_for_timeout(400)
    assert area.input_value().endswith("finden. Neu.")
    assert page.evaluate(f"{IN}.activeElement?.tagName") == "TEXTAREA"
    assert "inzwischen" in why.inner_text()
    area.type("er")
    assert area.input_value().endswith("Neu.er"), area.input_value()
    why.get_by_role("button", name="Speichern").click()
    page.wait_for_timeout(200)
    assert (
        "Fremde Fassung" in why.locator(".clash").inner_text()
        and "Neu.er" in why.locator(".clash").inner_text()
    )
    assert page.evaluate("window.full['automation.flur_licht'].reasons[0].text") == "Fremde Fassung"
    why.get_by_role("button", name="Beide zusammenführen").click()
    assert area.input_value().startswith("Fremde Fassung") and area.input_value().endswith("Neu.er")
    why.get_by_role("button", name="Speichern").click()
    page.wait_for_timeout(400)
    assert page.evaluate("window.full['automation.flur_licht'].reasons[0].text").endswith("Neu.er")
    why.get_by_role("button", name="Bearbeiten").click()
    why.get_by_role("button", name="Löschen").click()
    page.wait_for_timeout(400)
    assert page.evaluate("window.full['automation.flur_licht'].reasons.length") == 1
    # Speicher voll: klare Meldung, Text bleibt
    notes = page.locator(".sec-notes")
    notes.get_by_role("button", name="Bearbeiten").click()
    notes.locator("textarea").fill("Neuer Text")
    page.evaluate("window.storageFull=true")
    notes.get_by_role("button", name="Speichern").click()
    page.wait_for_timeout(150)
    assert "nicht auf die Platte" in page.locator(".toast").last.inner_text()
    assert notes.locator("textarea").input_value() == "Neuer Text"
    # HA-Neustart bei offener Seite: Seite bleibt lesbar, Entwurf bleibt, danach geht Speichern wieder
    page.evaluate("()=>{window.storageFull=false;window.restartHA()}")
    page.wait_for_timeout(250)
    assert page.locator(".strip.lost").count() == 1
    assert notes.locator("textarea").input_value() == "Neuer Text"
    page.wait_for_timeout(5600)
    assert page.locator(".strip.lost").count() == 0
    assert page.evaluate("window.subs.size") == 1
    assert notes.locator("textarea").input_value() == "Neuer Text"
    # Neuladen der Seite: Entwurf kommt aus sessionStorage zurück
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    page.goto(page.evaluate("performance.getEntriesByType('navigation')[0].name"))
    page.wait_for_timeout(600)
    assert notes.locator("textarea").input_value() == "Neuer Text"
    notes.get_by_role("button", name="Speichern").click()
    page.wait_for_timeout(300)
    assert notes.locator("textarea").count() == 0 and "Neuer Text" in notes.inner_text()
    page.close()

    # Frage anderswo beantwortet: der Entwurf zieht zum Grund um
    page = page_for("path=/object/automation.frost")
    page.locator(".sec-why textarea").fill("Mein halber Satz")
    page.evaluate(
        "()=>{const b=window.book;b.questions=b.questions.filter(q=>q.object!=='automation.frost');window.bump()}"
    )
    page.wait_for_timeout(400)
    assert page.locator(".sec-why textarea").input_value() == "Mein halber Satz"
    page.locator(".sec-why .btn.main").click()
    page.wait_for_timeout(300)
    assert page.evaluate("window.full['automation.frost'].reasons[0].text") == "Mein halber Satz"
    page.close()

    # Nach einer Notiz kein Widerspruch unter „Warum so“
    page = page_for("path=/object/automation.frost")
    page.locator(".sec-notes").get_by_role("button", name="Notiz schreiben").click()
    page.locator(".sec-notes textarea").fill("Nur im Winter an.")
    page.locator(".sec-notes .btn.main").click()
    page.wait_for_timeout(400)
    assert (
        "niemand" not in page.locator(".sec-why").inner_text()
        and "Notiz weiter unten" in page.locator(".sec-why").inner_text()
    )
    page.close()

    # Zugänge: Fundorte anzeigen, eigenen Eintrag anlegen und löschen
    page = page_for("path=/access")
    body = page.locator("main").inner_text()
    assert "secrets.yaml, Zeile 3" in body and "configuration.yaml, Zeile 41" in body
    assert "esphome/bad.yaml, Zeile 12" in body and not page.evaluate("window.pwned")
    page.get_by_role("button", name="Passwort-Manager").click()
    page.locator("dialog input").nth(1).fill("Zettel im Safe")
    page.locator("dialog .btn.main").click()
    page.wait_for_timeout(400)
    assert "Zettel im Safe" in page.locator("main").inner_text()
    page.get_by_role("button", name="Löschen", exact=True).first.click()
    page.get_by_role("button", name="Wirklich löschen").first.click()
    page.wait_for_timeout(400)
    assert page.evaluate("book.access.own.length") == 1
    page.close()

    # Notfall: Schritte zeigen, Antwort eintragen, Hinweis auf der Übersicht
    page = page_for("path=/emergency")
    body = page.locator("main").inner_text()
    assert "192.0.2.5" in body and "Elektro Muster" in body and not page.evaluate("window.pwned")
    page.get_by_role("button", name="Ausfüllen: Worauf").click()
    page.locator("dialog textarea").fill("Heizung prüfen")
    page.locator("dialog .btn.main").click()
    page.wait_for_timeout(400)
    assert "Heizung prüfen" in page.locator("main").inner_text()
    page.get_by_role("button", name="Diese Seite drucken").click()
    page.wait_for_timeout(500)
    printed = page.evaluate(
        "document.querySelector('iframe[title]')?.contentDocument.body.innerText"
    )
    assert printed is None or ("Heizung prüfen" in printed and "Themen" not in printed)
    page.close()
    page = page_for("path=")
    assert "2 Angaben für den Notfall" in page.locator("main").inner_text()
    page.close()

    # Suche: Filter allein und zusammen mit einem Wort
    page = page_for("case=big&path=/search")
    page.locator("[data-k=sf-kind]").select_option("script")
    page.wait_for_timeout(100)
    total = page.evaluate("Object.values(book.objects).filter((o) => o.kind === 'script').length")
    assert page.locator("section .cnt").first.inner_text() == str(total)
    page.locator("[data-k=sf-look]").select_option("finding")
    page.get_by_role("button", name="Filter zurücksetzen").click()
    assert page.locator("section .cnt").count() == 0
    page.close()

    # Zurückgestellte Frage, verwaister Text, alles löschen
    page = page_for("path=/questions")
    page.locator(".quietbox summary").click()
    page.get_by_role("button", name="Wieder öffnen").click()
    page.wait_for_timeout(400)
    assert page.locator(".question").count() == 4 and page.locator(".closed").count() == 0
    page.close()
    page = page_for("path=/texts")
    page.get_by_role("button", name="Zuordnen").click()
    assert "Flur" in page.locator("dialog .pick label").first.inner_text()
    page.locator("dialog .pick input").first.check()
    page.locator("dialog .btn.main").click()
    page.wait_for_timeout(400)
    assert page.locator(".question").count() == 0
    page.get_by_role("button", name="Alle eigenen Texte löschen").click()
    assert page.locator("dialog .btn.danger").is_disabled()
    page.locator("dialog input[type=checkbox]").check()
    page.locator("dialog .btn.danger").click()
    page.wait_for_timeout(300)
    assert page.evaluate(
        "window.calls.some(c=>c.type==='hausbuch/userdata/delete'&&c.confirm===true)"
    )
    page.close()

    # Zurück führt an dieselbe Stelle, auch in nachgeladenen Listen
    page = page_for("case=big&path=/findings")
    for path, target, item in (
        ("/findings", 9000, ".finding a.btn"),
        ("/lookup", 12000, None),
        ("/changes", 3500, ".change a"),
    ):
        page.evaluate(
            "v=>{history.pushState(null,'','/hausbuch'+v);dispatchEvent(new Event('location-changed'))}",
            path,
        )
        page.wait_for_timeout(300)
        for _ in range(12):
            page.evaluate("t=>{window.panel.scrollTop=t}", target)
            page.wait_for_timeout(120)
        page.wait_for_timeout(350)
        before = page.evaluate("window.panel.scrollTop")
        assert before > target * 0.8, (path, before)
        page.evaluate("()=>window.panel.app.go('/hausbuch/chapter/ch-licht')")
        page.wait_for_timeout(500)
        assert page.evaluate("window.panel.scrollTop") == 0
        page.go_back()
        page.wait_for_timeout(700)
        after = page.evaluate("window.panel.scrollTop")
        assert abs(after - before) < 5, (path, before, after)
        # Nachladen des Buchs verschiebt nichts
        page.evaluate("window.bump()")
        page.wait_for_timeout(500)
        assert abs(page.evaluate("window.panel.scrollTop") - before) < 5, path
    page.close()

    # Buchsprache geht vor Benutzersprache; Nachschlagen; erste Erfassung; KI-Stufe; alter Kern ohne neue Felder
    page = page_for("lang=de&user=en")
    assert "Übersicht" in page.locator("header").inner_text()
    page.close()
    page = page_for("path=/lookup")
    page.locator(".find input")
    page.evaluate("()=>window.panel.app.go('/hausbuch/lookup')")
    page.locator(".tr .round").first.click()
    assert page.evaluate("window.moreInfo") == "binary_sensor.bewegung_flur"
    page.close()
    # Integrationen und Apps: Liste, Filter, Detailseite, verborgener Wert, böse Texte
    page = page_for("path=/parts")
    text = page.locator("main").inner_text()
    assert "Zigbee Home Automation" in text and "Mosquitto broker" in text and "läuft nicht" in text
    page.locator("[data-k=pq]").fill("mosq")
    page.wait_for_timeout(300)
    assert "Zigbee Home" not in page.locator("main .results").inner_text()
    page.locator("[data-k=pq]").fill("")
    page.wait_for_timeout(300)
    page.get_by_role("link", name="Zigbee Home Automation").click()
    page.wait_for_timeout(400)
    text = page.locator("main").inner_text()
    for words in (
        "/dev/ttyUSB0",
        "nicht angezeigt",
        ".storage/core.config_entries",
        "01ABC",
        "Neu konfigurieren",
        "Anlernen erlauben",
        "Licht bei Bewegung",
    ):
        assert words in text, words
    page.evaluate("()=>window.panel.app.go('/hausbuch/object/integration:unbekannt')")
    page.wait_for_timeout(400)
    assert (
        not page.evaluate("window.pwned") and not page.locator("main a[href^=javascript]").count()
    )
    page.evaluate("()=>window.panel.app.go('/hausbuch/object/app:mosquitto')")
    page.wait_for_timeout(400)
    assert "Port 1883" in page.locator("main").inner_text()
    assert page.locator("main a[href='/config/app/mosquitto/config']").count() == 1
    page.close()
    page = page_for("case=first&path=/changes")
    assert (
        "erste Erfassung" in page.locator("main").inner_text()
        and "nichts geändert" not in page.locator("main").inner_text()
    )
    page.close()
    for level, words in (("public", "vorher ersetzt"), ("owner", "unverändert")):
        page = page_for(f"ai=1&level={level}")
        page.locator("button[aria-label='Weitere Aktionen']").click()
        page.get_by_role("button", name="Neu erfassen").click()
        page.wait_for_timeout(200)
        text = page.locator("dialog").inner_text()
        assert words in text and "1. Januar" in text, text
        page.close()
    for view in (
        "",
        "/chapter/ch-licht",
        "/object/automation.flur_licht",
        "/questions",
        "/texts",
        "/changes",
        "/lookup",
    ):
        page = page_for(f"legacy=1&path={view}")
        assert page.locator(".message").count() == 0, view
        page.close()
    page = page_for("case=full")
    assert "nicht gespeichert" in page.locator("[role=alert]").inner_text()
    page.close()
    page = page_for("path=/chapter/ch-licht")
    use = page.locator(".sec-use").inner_text()
    assert "Zahl" in use and "Skript" in use and "Weiteres" in use and "Drei weitere" in use
    page.close()


def run():
    base = serve()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        errors = []

        def page_for(query, size=(1280, 800)):
            page = browser.new_page(viewport={"width": size[0], "height": size[1]})
            page.on("pageerror", lambda e: errors.append(f"{query}: {e}"))
            page.on("console", lambda m: m.type == "error" and errors.append(f"{query}: {m.text}"))
            page.goto(f"{base}?{query}")
            page.wait_for_timeout(500)
            return page

        # Schadnamen bleiben Text, fremde Links werden nicht zu Links
        for view in (
            "",
            "/chapter/ch-rest",
            "/object/automation.rest_0",
            "/search/img",
            "/rooms/bad",
            "/search/%3Cimg%20src=x%20onerror=window.pwned=1%3E",
            "/chapter/%3Cimg%3E",
            "/object/__proto__",
            "/constructor",
        ):
            page = page_for(f"path={view}")
            assert page.evaluate("window.pwned") is None, view
            assert not page.evaluate(f"{IN}.querySelectorAll('img[src=x],[onerror]').length"), view
            assert not page.evaluate(
                f"[...{IN}.querySelectorAll('a')].filter(a=>!/^(\\/|#)/.test(a.getAttribute('href'))).length"
            ), view
            page.close()
        page = page_for("")
        got = page.evaluate("""async()=>{const {safePath}=await import('/custom_components/hausbuch/frontend/base.js?v=1');
          return ['/config/x','/dashboard-zuhause/1','//evil.example','/\\\\evil','javascript:alert(1)','/fremd/x','/config/../api','https://x.y','/%2e%2e/config','/config/a b',null,'/toString'].map(x=>!!safePath(x,{'dashboard-zuhause':{}}))}""")
        assert got == [True, True] + [False] * 10, got

        # hass sehr oft gesetzt: nichts wird neu gezeichnet
        n = page.evaluate(f"""async()=>{{let n=0;const o=new MutationObserver(m=>n+=m.length);o.observe({IN},{{subtree:true,childList:true,attributes:true}});
          const t=performance.now();window.tick(500);window.ms=performance.now()-t;await new Promise(r=>setTimeout(r,60));return n}}""")
        assert n == 0, n
        assert page.evaluate("window.ms") < 60

        # Frage mit einem Klick, Zähler sinkt
        before = page.evaluate("window.calls.length")
        page.locator(".question .btn.main").click()
        page.wait_for_timeout(150)
        assert page.evaluate(
            f"window.calls.slice({before}).some(c=>c.type==='hausbuch/question/answer'&&c.answer==='confirm')"
        )
        assert page.locator(".question .ask").inner_text().startswith("Warum gibt es")
        # Entwurf übersteht Neuzeichnen und Speicherfehler
        page.locator(".question textarea").fill("Damit nichts einfriert")
        page.evaluate("window.failNext=true")
        page.locator(".question .btn.main").click()
        page.wait_for_timeout(150)
        assert page.locator(".question textarea").input_value() == "Damit nichts einfriert"
        page.evaluate("window.setStatus({running:true,phase:'logic',progress:.4})")
        page.wait_for_timeout(100)
        assert page.locator(".question textarea").input_value() == "Damit nichts einfriert"
        assert page.locator(".strip .pc").inner_text() == "40 %"
        page.evaluate("window.setStatus({running:false})")
        page.wait_for_timeout(200)
        page.locator(".question .btn.main").click()
        page.wait_for_timeout(200)

        # Weg über Bild, Browser-Zurück, Suche mit erhaltenem Fokus
        page.locator(".spot.c-light").click()
        page.wait_for_timeout(300)
        assert page.url.endswith("/hausbuch/chapter/ch-licht")
        page.go_back()
        page.wait_for_timeout(200)
        assert page.locator(".hero").count() == 1
        page.locator(".find input").click()
        page.keyboard.type("licht flur", delay=60)
        page.wait_for_timeout(500)
        assert page.locator(".find input").input_value() == "licht flur"
        assert page.locator(".results li").count() > 0
        page.go_back()
        page.wait_for_timeout(200)
        assert page.locator(".hero").count() == 1
        page.close()

        # Notiz schreiben, ändern, löschen
        page = page_for("path=/chapter/ch-heizung")
        page.locator(".sec-notes").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        page.get_by_role("button", name="Notiz schreiben").click()
        page.locator(".sec-notes textarea").fill("Pumpe sitzt hinter dem Speicher.")
        page.locator(".sec-notes .btn.main").click()
        page.wait_for_timeout(250)
        assert "Pumpe sitzt" in page.locator(".sec-notes").inner_text()
        page.locator(".sec-notes").get_by_role("button", name="Bearbeiten").click()
        page.wait_for_timeout(200)
        page.locator(".sec-notes").get_by_role("button", name="Löschen").click()
        page.wait_for_timeout(300)
        assert "Pumpe sitzt" not in page.locator(".sec-notes").inner_text()
        # Umbenennen und Verschieben
        page.get_by_role("button", name="Thema bearbeiten").click()
        page.locator("dialog input[type=text]").fill("Wärme")
        page.locator("dialog .btn.main").click()
        page.wait_for_timeout(300)
        assert page.locator("h1").inner_text() == "Wärme"
        page.get_by_role("button", name="Teile verschieben").click()
        page.locator("dialog input[type=checkbox]").nth(1).check()
        page.locator("dialog select").select_option("+")
        page.locator("dialog input[type=text]").fill("Garten im Winter")
        page.locator("dialog .btn.main").click()
        page.wait_for_timeout(300)
        assert page.evaluate("window.book.chapters.at(-1).title") == "Garten im Winter"
        assert (
            page.evaluate("window.book.chapters.find(c=>c.id==='ch-heizung').objects.length") == 1
        )
        # Schaubild mit der Tastatur
        node = page.locator(".flow .node.go").first
        node.focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        assert "/hausbuch/object/" in page.url or page.evaluate("window.moreInfo")
        # Abmelden beim Entfernen, zweites Einhängen geht
        assert page.evaluate("window.subs.size") == 1
        page.evaluate("window.panel.remove()")
        page.wait_for_timeout(50)
        assert page.evaluate("window.subs.size") == 0
        page.evaluate("document.querySelector('#shell').append(window.panel)")
        page.wait_for_timeout(200)
        assert page.evaluate("window.subs.size") == 1
        page.close()

        # Neue Felder dürfen da sein oder fehlen; Schritt 0 ist ein Hinweis
        page = page_for("path=/object/automation.flur_licht")
        assert page.locator(".proof li").count() == 2
        assert page.locator(".hints p").count() == 1
        assert "beginnt der Ablauf von vorn" in page.locator(".sec-flow").inner_text()
        assert page.locator(".lanes > .lane").count() == 3
        page.close()

        # Ablaufbild: Verzweigungen als Spuren, viele Nachbarn gesammelt statt weggelassen
        page = page_for("path=/object/automation.alles_aus")
        assert page.locator(".lanes > .lane").count() == 4
        assert page.locator(".scard").count() == 12
        page.wait_for_selector(".flow .node")
        names = " ".join(page.locator(".flow .node title").all_text_contents())
        assert "probe_8" in names and "switch.probe_5" in names
        page.close()

        # Uhrzeit und Nachricht stehen im Schaubild, ein Sammelkasten zeigt seinen Inhalt
        assert page_has(page_for, "/object/automation.alles_aus", ".flow .k-trigger", 1)
        assert page_has(page_for, "/object/automation.alles_aus", ".flow .k-message", 1)
        page = page_for("path=/object/automation.alles_aus")
        page.locator(".flow .go").first.click()
        assert page.locator("dialog li").count() == 9
        page.close()

        # Eigene Listen: filtern, ordnen, Energie und YAML
        page = page_for("path=/automations")
        full = page.locator(".listing li").count()
        assert full > 5
        page.locator("[data-k=li-q]").fill("zirkulation")
        page.wait_for_timeout(300)
        assert page.locator(".listing li").count() == 1
        page.locator("[data-k=li-q]").fill("")
        page.locator("[data-k=li-group]").select_option("room")
        page.wait_for_timeout(300)
        assert page.locator(".listing li").count() == full
        assert "Flur" in page.locator(".listing h2").all_text_contents().__str__()
        page.close()
        page = page_for("path=/scripts")
        # Bei Skripten heißt „off“ nur, dass sie gerade nicht laufen.
        assert "ausgeschaltet" not in page.locator(".listing").inner_text()
        page.close()
        page = page_for("path=/helpers")
        page.locator("[data-k=li-show]").select_option("unused")
        assert "PV heute" in page.locator(".listing").inner_text()
        page.close()
        page = page_for("path=/energy")
        words = page.locator("main").inner_text()
        assert "PV Summe" in words and "0,32" in words and "neue art" in words
        assert page.locator(".tree .tree").count() == 2
        page.close()
        page = page_for("path=/yaml")
        page.locator("details.room", has_text="templates.yaml").locator("summary").click()
        page.wait_for_selector("details[open] .results li")
        assert "PV Summe" in page.locator("details[open]").inner_text()
        page.close()

        # Räume: was hierher gehört und was nur hierher wirkt, mit Grund
        page = page_for("path=/rooms/flur")
        also = page.locator("details.room[open] .also").inner_text()
        assert "Zirkulation" in also and "Bewegung Flur" in also
        page.close()
        page = page_for("path=/object/script.sanft_dimmen")
        assert page.locator(".proof, .hints").count() == 0
        page.close()
        page = page_for("path=/object/automation.frost")
        assert page.locator(".inputs dt").count() == 3
        page.close()
        page = page_for("path=/changes")
        page.locator(".quietbox summary").click()
        page.wait_for_timeout(100)
        assert page.locator(".quietbox .change").count() == 2
        page.close()
        page = page_for("ai=1")
        page.get_by_role("button", name="Weitere Aktionen").click()
        page.get_by_role("button", name="Neu erfassen").click()
        page.wait_for_timeout(200)
        assert "Gerätenamen" in page.locator("dialog").inner_text()
        page.locator("dialog input[type=checkbox]").uncheck()
        page.locator("dialog .btn.main").click()
        page.wait_for_timeout(100)
        assert page.evaluate("window.calls.some(c=>c.type==='hausbuch/run'&&c.ai===false)")
        page.close()

        # HA erzeugt das Element und setzt die Werte, bevor das Modul geladen ist
        page = page_for("early=1")
        assert page.locator(".hero").count() == 1
        page.close()

        # Erster Lauf bis zum fertigen Buch
        page = page_for("case=empty")
        page.get_by_role("button", name="Haus erfassen").click()
        page.wait_for_timeout(400)
        assert page.locator(".building").count() == 1
        page.wait_for_timeout(2200)
        assert page.locator(".hero").count() == 1
        page.close()

        # Druckfassung
        page = page_for("path=/print")
        page.evaluate(
            "()=>{const a=Node.prototype.appendChild;window.printed=0;const o=document.body.append.bind(document.body);document.body.append=(...x)=>{o(...x);x.forEach(f=>{if(f.tagName==='IFRAME'){f.contentWindow.print=()=>{window.printed++};window.frame=f}})}}"
        )
        page.get_by_text("Vollständig").click()
        page.get_by_role("button", name="Drucken oder als PDF").click()
        page.wait_for_timeout(1500)
        assert page.evaluate("window.printed") == 1
        assert (
            page.evaluate("window.frame.contentDocument.querySelectorAll('article').length") == 15
        )
        paper = page.evaluate("window.frame.contentDocument.body.textContent")
        assert "secrets.yaml, Zeile 3" in paper and "Umschlag im Tresor" in paper
        html = page.evaluate("window.frame.contentDocument.documentElement.outerHTML")
        page.close()

        extra(page_for)

        # Kontrast mindestens 4,5:1
        for dark in ("", "&dark=1"):
            for view in (
                "",
                "/chapter/ch-licht",
                "/object/automation.flur_licht",
                "/findings",
                "/changes",
                "/rooms/flur",
                "/lookup",
                "/print",
                "/texts",
                "/questions",
                "/access",
                "/emergency",
                "/search/licht",
                "/automations",
                "/helpers",
                "/energy",
                "/yaml",
            ):
                page = page_for(f"path={view}{dark}")
                bad = page.evaluate(CONTRAST)
                assert not bad, (view, dark, bad)
                page.close()

        # Große Anlage: zügig und ohne waagerechtes Rollen
        page = page_for("case=big", (390, 844))
        for view in (
            "",
            "/chapter/ch-x0",
            "/chapter/ch-x1",
            "/chapter/ch-rest",
            "/findings",
            "/questions",
            "/lookup",
            "/rooms/bad",
            "/automations",
            "/helpers",
            "/energy",
            "/yaml",
        ):
            ms = page.evaluate(
                "async v=>{const t=performance.now();history.pushState(null,'','/hausbuch'+v);dispatchEvent(new Event('location-changed'));return performance.now()-t}",
                view,
            )
            page.wait_for_timeout(300)
            wide = page.evaluate("window.panel.scrollWidth-window.panel.clientWidth")
            assert wide <= 0, (view, wide)
            assert ms < 250, (view, ms)
        page.close()
        assert not errors, errors
        browser.close()
        return html


def test_panel():
    run()


if __name__ == "__main__":
    out = run()
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(out)
    print("alles in Ordnung")
