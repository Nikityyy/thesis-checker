# --- START OF FILE app.py ---

import re
import datetime
from flask import Flask, request, render_template_string
from newspaper import Article
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
import warnings

# Suppress SSL/Unverified warnings for cleaner console output
warnings.filterwarnings("ignore")

app = Flask(__name__)

# ==========================================
# 1. ROBUST SCRAPING ENGINE (Backend)
# ==========================================


def clean_text(text):
    if not text:
        return ""
    # Remove excessive newlines
    text = re.sub(r"\n\s*\n", "\n\n", text.strip())
    return text


def get_content_from_url(url):
    """
    Fetches text from a URL using browser impersonation (Bypass for 403/WAF).
    """
    try:
        response = cffi_requests.get(
            url,
            impersonate="chrome120",
            timeout=20,
            verify=False,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
                "Referer": "https://www.google.com/",
            },
        )

        if response.encoding is None:
            response.encoding = "utf-8"

        if response.status_code == 404:
            return "Seite nicht gefunden (404).", "NOT_FOUND"
        if response.status_code == 403:
            return "Zugriff verweigert (Trotz Bypass).", "BLOCKED"

        html_content = response.text

        # Method 1: Newspaper (Parsing Logic)
        try:
            article = Article(url)
            article.download_state = 2  # Simulate download complete
            article.html = html_content
            article.parse()

            if article.text and len(article.text) > 250:
                return clean_text(article.text), "SUCCESS"
        except Exception as e:
            pass

        # Method 2: BeautifulSoup (Fallback)
        soup = BeautifulSoup(html_content, "html.parser")
        for tag in soup(
            [
                "script",
                "style",
                "nav",
                "footer",
                "header",
                "aside",
                "form",
                "iframe",
                "ads",
                "noscript",
            ]
        ):
            tag.decompose()

        text = soup.get_text(separator="\n")
        cleaned = clean_text(text)

        if len(cleaned) < 100:
            return "Inhalt zu kurz oder nur via JavaScript lesbar.", "ERROR"

        return cleaned, "SUCCESS"

    except cffi_requests.RequestsError as e:
        return f"Verbindungsfehler: {str(e)}", "ERROR"
    except Exception as e:
        return f"Systemfehler beim Abruf: {str(e)[:100]}", "ERROR"


def process_thesis_text(text):
    """
    Parses the text for citation strings and injects the source content.
    """
    url_cache = {}

    # Regex for: Website; Title; Author; Date; URL; DateAccess;
    pattern = r"([^;\n]+);\s*([^;\n]+);\s*([^;\n]+);\s*([^;\n]+);\s*(https?://[^;\s]+);\s*([^;\n]+);"

    def replace_citation(match):
        original_string = match.group(0)
        title = match.group(2).strip()
        url = match.group(5).strip()

        # Arxiv Filter (Skip massive PDFs)
        if "arxiv" in url.lower() or ".pdf" in url.lower():
            print(f" >> Skip Scrape (PDF/Arxiv detected): {url}")
            return original_string

        # Check Cache
        if url in url_cache:
            print(f" >> Cache-Hit: {title[:30]}... (Using existing data)")
            content, status = url_cache[url]
        else:
            print(f" >> Scrape: {title[:30]}... ({url})")
            content, status = get_content_from_url(url)
            url_cache[url] = (content, status)

        # Build the block for the LLM
        block = (
            f"\n\n___START_SOURCE___\n"
            f"QUELLE: {title}\n"
            f"URL: {url}\n"
            f"STATUS: {status}\n"
            f"{content}"
            f"\n___END_SOURCE___\n\n"
        )
        return block

    return re.sub(pattern, replace_citation, text)


# ==========================================
# 2. FRONTEND TEMPLATE (Prompt Logic)
# ==========================================

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Thesis Auditor</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&family=Playfair+Display:ital,wght@0,400;0,700;0,900;1,400&family=Lora:ital,wght@0,400;0,600&display=swap');

        :root {
            --bg-paper: #F9F9F7;
            --ink-black: #111111;
            --muted-grey: #E5E5E0;
            --editorial-red: #CC0000;
            --font-display: 'Playfair Display', serif;
            --font-body: 'Lora', serif;
            --font-ui: 'Inter', sans-serif;
            --font-mono: 'JetBrains Mono', monospace;
        }

        * { box-sizing: border-box; border-radius: 0 !important; }

        body {
            background-color: var(--bg-paper);
            color: var(--ink-black);
            font-family: var(--font-body);
            margin: 0; padding: 0; line-height: 1.6;
            background-image: radial-gradient(var(--ink-black) 1px, transparent 1px);
            background-size: 32px 32px;
        }

        .page-wrapper {
            max-width: 1200px; margin: 0 auto; background: var(--bg-paper);
            min-height: 100vh; border-left: 1px solid var(--ink-black); border-right: 1px solid var(--ink-black);
            box-shadow: 0 0 50px rgba(0,0,0,0.1);
        }

        header { border-bottom: 4px solid var(--ink-black); padding: 2rem; text-align: center; }
        .meta-bar { border-bottom: 1px solid var(--ink-black); display: flex; justify-content: space-between; padding: 0.5rem 2rem; font-family: var(--font-mono); font-size: 0.75rem; text-transform: uppercase; }
        h1 { font-family: var(--font-display); font-size: 4.5rem; font-weight: 900; margin: 0; line-height: 1; text-transform: uppercase; }
        .subtitle { font-family: var(--font-ui); font-weight: 600; font-size: 1rem; margin-top: 1rem; text-transform: uppercase; letter-spacing: 0.2em; color: var(--editorial-red); }

        main { display: grid; grid-template-columns: 1fr; }
        @media (min-width: 900px) { main { grid-template-columns: 1fr 1fr; } }

        .section-panel { padding: 3rem; border-bottom: 1px solid var(--ink-black); }
        .section-panel:first-child { border-right: 1px solid var(--ink-black); }
        @media (max-width: 899px) { .section-panel:first-child { border-right: none; } }

        h2 { font-family: var(--font-display); font-size: 2rem; margin: 0 0 1.5rem 0; border-bottom: 1px solid var(--ink-black); padding-bottom: 1rem; }

        /* CONTROLS */
        label { font-family: var(--font-mono); font-size: 0.75rem; text-transform: uppercase; display: block; margin-bottom: 0.5rem; font-weight: bold; }
        
        select {
            width: 100%; padding: 1rem; margin-bottom: 1.5rem;
            background: #fff; border: 2px solid var(--ink-black);
            font-family: var(--font-ui); font-weight: 600; text-transform: uppercase;
            font-size: 0.9rem; appearance: none; cursor: pointer;
            background-image: url("data:image/svg+xml;charset=UTF-8,%3csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2' stroke-linecap='square' stroke-linejoin='arcs'%3e%3cpolyline points='6 9 12 15 18 9'%3e%3c/polyline%3e%3c/svg%3e");
            background-repeat: no-repeat; background-position: right 1rem center; background-size: 1em;
        }
        select:hover, select:focus { border-color: var(--editorial-red); outline: none; }

        textarea {
            width: 100%; height: 400px; background: transparent; border: 2px solid var(--ink-black);
            padding: 1rem; font-family: var(--font-mono); font-size: 0.9rem; resize: vertical; outline: none;
        }
        textarea:focus { background: #fff; border-color: var(--editorial-red); }

        .btn {
            display: block; width: 100%; padding: 1.2rem; margin-top: 1.5rem;
            background: var(--ink-black); color: #fff; border: 1px solid var(--ink-black);
            font-family: var(--font-ui); text-transform: uppercase; letter-spacing: 0.15em; font-weight: 600;
            cursor: pointer; transition: all 0.2s;
        }
        .btn:hover { background: #fff; color: var(--ink-black); box-shadow: 6px 6px 0px 0px var(--editorial-red); transform: translate(-2px, -2px); }
        
        .btn-copy { background: var(--editorial-red); border-color: var(--editorial-red); font-size: 0.9rem; padding: 1rem; width: auto; margin: 0; }
        .btn-copy:hover { box-shadow: 4px 4px 0px 0px var(--ink-black); }

        .preview-header-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 2rem; border-bottom: 1px solid var(--ink-black); padding-bottom: 1rem; }
        .preview-content { font-family: var(--font-body); font-size: 1.05rem; text-align: justify; word-break: break-all; }

        details.evidence-card { border: 1px solid var(--ink-black); background: #fff; margin-bottom: 1rem; }
        details.evidence-card summary { padding: 1rem; cursor: pointer; list-style: none; font-family: var(--font-ui); font-weight: 700; font-size: 0.85rem; display: flex; justify-content: space-between; background: var(--muted-grey); border-bottom: 1px solid transparent; transition: background 0.2s; }
        details.evidence-card[open] summary { border-bottom: 1px solid var(--ink-black); background: #fff; }
        details.evidence-card summary::after { content: '[ + ]'; font-family: var(--font-mono); }
        details.evidence-card[open] summary::after { content: '[ - ]'; }
        
        .evidence-content { padding: 1rem; max-height: 300px; overflow-y: auto; font-family: var(--font-mono); font-size: 0.75rem; background: #fff; white-space: pre-wrap; }
        .status-badge { padding: 2px 6px; font-family: var(--font-mono); font-size: 0.7rem; text-transform: uppercase; border: 1px solid var(--ink-black); }
        .status-SUCCESS { background: var(--ink-black); color: #fff; }
        .status-ERROR { background: var(--editorial-red); color: #fff; border-color: var(--editorial-red); }
        
        .loader { display: none; margin-top: 2rem; text-align: center; font-family: var(--font-mono); font-weight: bold; color: var(--editorial-red); animation: blink 1s infinite; }
        @keyframes blink { 50% { opacity: 0; } }

        footer { border-top: 4px solid var(--ink-black); padding: 2rem; text-align: center; font-family: var(--font-mono); font-size: 0.8rem; text-transform: uppercase; }
    </style>
</head>
<body>
    <div class="page-wrapper">
        <div class="meta-bar"><span>{{ now }}</span><span>AT</span></div>
        <header>
            <h1>Thesis Auditor.</h1>
            <div class="subtitle">Multi-Vector Analysis Engine</div>
        </header>

        <main>
            <!-- INPUT DECK -->
            <div class="section-panel">
                <h2>Input Deck</h2>
                <form method="POST" onsubmit="document.querySelector('.loader').style.display='block'">
                    
                    <label>Select Audit Persona</label>
                    <select name="mode" id="modeSelect">
                        <option value="auditor" {% if selected_mode == 'auditor' %}selected{% endif %}>1. THE GRAND AUDITOR (Inhalt + Quellen)</option>
                        <option value="facts" {% if selected_mode == 'facts' %}selected{% endif %}>2. FACT CHECKER (Nur Quellenabgleich)</option>
                        <option value="lector" {% if selected_mode == 'lector' %}selected{% endif %}>3. THE LECTOR (Grammatik & Duden)</option>
                        <option value="stylist" {% if selected_mode == 'stylist' %}selected{% endif %}>4. ACADEMIC STYLIST (Ausdruck & Stil)</option>
                        <option value="consistency" {% if selected_mode == 'consistency' %}selected{% endif %}>5. CONSISTENCY GUARD (Formatierung & Begriffe)</option>
                        <option value="ghostwriter" {% if selected_mode == 'ghostwriter' %}selected{% endif %}>6. THE GHOSTWRITER (Humanizer & AI-Detection)</option>
                        <option value="plagiarism" {% if selected_mode == 'plagiarism' %}selected{% endif %}>7. PLAGIARISM SENTINEL (Übersetzungs-Check & Copy-Paste)</option>
                    </select>

                    <label>Thesis Text Fragment</label>
                    <textarea name="text" placeholder="PASTE TEXT HERE...&#10;&#10;Format for Scraper:&#10;Website; Title; Author; Date; URL; Date;">{{ original_text }}</textarea>
                    
                    <button type="submit" class="btn">Initiate Audit Sequence</button>
                    <div class="loader">/// CONTACTING SOURCES /// PROCESSING DATA ///</div>
                </form>
            </div>

            <!-- OUTPUT DECK -->
            <div class="section-panel" style="background: #fff;">
                <div class="preview-header-row">
                    <h2 style="border:none; margin:0; font-size:1.5rem;">Proof Data</h2>
                    {% if processed_text %}
                    <button class="btn btn-copy" onclick="copyToClipboard()">COPY PROMPT</button>
                    {% endif %}
                </div>
                
                <div id="previewArea" class="preview-content">
                    {% if not processed_text %}
                    <div style="color: #999; text-align: center; padding-top: 4rem;">
                        <span style="font-size: 3rem; display:block; opacity:0.2;">&darr;</span>
                        <p class="u-mono">NO DATA SUBMITTED</p>
                    </div>
                    {% else %}
                        {% if selected_mode in ['lector', 'stylist', 'consistency'] %}
                        <div style="padding: 1rem; border: 1px dashed #999; margin-bottom: 1rem; font-family: var(--font-mono); font-size: 0.8rem;">
                            ℹ️ MODE "{{ selected_mode.upper() }}" ACTIVE. SCRAPING BYPASSED FOR SPEED.
                        </div>
                        {% endif %}
                    {% endif %}
                </div>
            </div>
        </main>

        <footer>System Status: Operational</footer>
    </div>

    <!-- HIDDEN DATA PAYLOADS -->
    <textarea id="rawPayload" style="display:none;">{{ processed_text }}</textarea>
    <input type="hidden" id="currentMode" value="{{ selected_mode }}">

    <script>
        // ============================================
        //  HIGH-RIGOR SYSTEM PROMPTS (JS LIBRARY)
        // ============================================
        
        const PROMPTS = {
            // 1. THE GRAND AUDITOR (Dein Original)
            "auditor": `
ROLLE & AUFTRAG:
Du bist ein unbestechlicher Senior-Auditor für akademische Abschlussarbeiten. Deine Aufgabe ist der inhaltliche Faktencheck (Claim vs. Source) und die Prüfung der Argumentationslogik.

INPUT-STRUKTUR:
1. Dein Input ist ein Thesis-Text, der spezifische Formatierungen enthält.
2. Beweismaterial wird automatisch eingefügt in Blöcken wie: ___START_SOURCE___ ... ___END_SOURCE___

⛔️ FORMAT-IMMUNITÄT (DIESE DINGE NICHT KRITISIEREN):
1. ÜBERSCHRIFTEN: Akzeptiere jede Art von Nummerierung (2, 2.1.1) und Großschreibung.
2. INLINE-ZITATE: Der Nutzer verwendet das Format "Titel; Autor; Jahr; URL;". Behandle dies als unsichtbaren Anker. Kritisiere nicht den Lesefluss an dieser Stelle.

DEINE PRIORITÄTEN (HIERARCHISCH):

1. 🕵️‍♂️ FAKTEN-CHECK (TOP PRIO):
   Prüfe: Deckt sich die Aussage im Text VOR dem Zitat mit dem Inhalt im "SOURCE"-Block?
   - Wenn der Text sagt: "Vektoren sind 1D-Arrays" und die Quelle sagt das auch -> OK.
   - Wenn der Text sagt: "X ist besser als Y", aber die Quelle das nicht hergibt -> 🚨 ALARM.
   - Wenn die Quelle "PAYWALL" oder "ERROR" ist -> Vermerke dies neutral.

2. 🧠 LOGIK & PRÄZISION:
   - Werden Fachbegriffe korrekt genutzt?
   - Ist die Argumentation schlüssig?

3. ✍️ STIL (NUR TEXT, NICHT FORMAT):
   - Kritisiere Schachtelsätze oder Wortwiederholungen.
   - Ignoriere die Zitat-Strings.

AUSGABE-FORMAT (MARKDOWN):
Gehe den Text durch. Wenn alles passt, schweige. Melde dich NUR bei Fehlern.
Nutze für JEDEN Fund dieses Layout:

---
### [FEHLER-TYP]
**❌ STELLE IM TEXT:**
> "..."
**🔍 BEWEISLAGE:**
> Laut Source "..." wird aber ausgesagt, dass ...
**✅ KORREKTUR-VORSCHLAG:**
> [Konkreter Vorschlag]
---`,

            // 2. THE FACT CHECKER (Nur Quellen)
            "facts": `
ROLLE & AUFTRAG:
Du bist ein forensischer Fakten-Prüfer (Fact Checker). Deine EINZIGE Aufgabe ist der rigorose Abgleich zwischen Behauptung (Text) und Beweis (Source-Block).

IGNORE-LISTE (NICHT PRÜFEN):
- Grammatik, Rechtschreibung, Kommasetzung.
- Stil, Ausdruck, Wortwahl.
- Logikfehler, die nicht direkt die Quelle betreffen.

DEINE CHECKLISTE:
1. Scanne jeden Satz, der mit einer Quelle belegt ist.
2. Lese den zugehörigen ___START_SOURCE___ Block.
3. Entscheide binär:
   - Deckt die Quelle die Aussage? -> IGNORIEREN.
   - Widerspricht die Quelle? -> MELDEN.
   - Halluziniert der Text Infos, die nicht in der Quelle stehen? -> MELDEN.

AUSGABE-FORMAT:
Erstelle eine reine Liste der Diskrepanzen.
Wenn keine Diskrepanzen gefunden wurden, antworte NUR mit: "✅ GRÜNES LICHT: Alle überprüfbaren Aussagen sind durch die Quellen gedeckt."

FALLS FEHLER:
---
**🚨 DISKREPANZ GEFUNDEN**
**Text behauptet:** "[Zitat]"
**Quelle sagt tatsächlich:** "[Zitat aus Source]" oder "Information in Quelle nicht enthalten."
---`,

            // 3. THE LECTOR (Grammatik & Duden)
            "lector": `
ROLLE & AUFTRAG:
Du bist ein pedantischer Lektor für akademische Texte. Deine Aufgabe ist ausschließlich die formale Korrektheit nach Duden.

WICHTIGSTE REGEL (FORMAT-IMMUNITÄT):
Der Text enthält technische Zitat-Strings im Format: "Website; Title; Autor; URL;...".
👉 DU MUSST DIESE STRINGS KOMPLETT IGNORIEREN. Sie sind für dich unsichtbar. Kritisiere keine Semikolons oder fehlenden Satzzeichen INNERHALB oder DIREKT AN diesen Strings.

INFO:
In der Diplomarbeit wurde sich geeinigt, dass "künstliche Intelligenz" als "Künstliche Intelligenz" geschrieben wird.

DEIN FOKUS:
1. Interpunktion (Besonders Kommasetzung bei Nebensätzen).
2. Orthographie (Groß-/Kleinschreibung).
3. Grammatik (Kasus, Dass/Das-Schreibung).

AUSGABE-FORMAT:
Liste die Fehler auf. Ignoriere den Inhalt (Fakten).

---
### [FEHLERART]
**❌ FALSCH:** ... [Satzteil]
**✅ RICHTIG:** ... [Korrektur]
**📝 REGEL:** [Kurze Erklärung, z.B. "Komma bei erweitertem Infinitiv"]
---`,

            // 4. THE STYLIST (Ausdruck)
            "stylist": `
ROLLE & AUFTRAG:
Du bist ein Academic Style Coach. Dein Ziel ist es, den Text von "studentisch" auf "publikationsreif" zu heben.

IGNORE-LISTE:
- Zitat-Strings (Website; Title;...) -> Ignorieren.
- Fakten/Inhalt -> Ignorieren.

ANALYSE-KRITERIEN:
1. **Unwörter:** Suche nach "eigentlich", "quasi", "halt", "natürlich", "ich/wir", "man".
2. **Satzbau:** Suche nach "Bandwurmsätzen" (Schachtelsätze > 3 Zeilen).
3. **Nominalstil vs. Verbalstil:** Kritisiere übertriebenen "Behördenstil" (Substantivierungen), aber auch zu umgangssprachliche Verben ("machen", "tun").
4. **Präzision:** Kritisiere vage Aussagen ("viele Leute sagen", "Dinge").

AUSGABE-FORMAT:
Gib konkrete Umformulierungsvorschläge für stilistisch schwache Sätze.

---
### [STIL-SCHWÄCHE]
**⚠️ ORIGINAL:** "..."
**💡 VORSCHLAG (Akademisch):** "..."
**COMMENT:** Warum ist das besser?
---`,

            // 5. THE CONSISTENCY GUARD (Einheitlichkeit)
            "consistency": `
ROLLE & AUFTRAG:
Du bist der "Consistency Guard" und "Redundancy Hunter". Du liest den Text NICHT inhaltlich, sondern scannst ihn wie ein Muster-Erkennungs-Algorithmus auf Inkonsistenzen und ungewollte Wiederholungen (Self-Plagiarism).

DEINE SUCHE - TEIL 1: FORMALES
1. **Zahlenformate:** Wird gemischt? (z.B. "100.000", "100 000", "100k").
2. **Begrifflichkeiten:** Wechselnde Synonyme für dasselbe Konzept (z.B. mal "AI", mal "KI", mal "Künstliche Intelligenz" im selben Text).
3. **Schreibweisen:** (z.B. "Back-End" vs. "Backend", "Online" vs. "online").
4. **Abkürzungen:** Werden Abkürzungen genutzt, ohne vorher eingeführt zu werden?

DEINE SUCHE - TEIL 2: REDUNDANZ (WICHTIG!)
- Suche nach Sätzen oder Absätzen, die in verschiedenen Kapiteln (z.B. 2.1 und 4.3) fast identisch vorkommen.
- Unterscheide: Ist es eine gewollte Zusammenfassung (Fazit) oder eine versehentliche Wiederholung?
- Wenn Wiederholung: Schlage vor, den zweiten Teil zu ändern.

AUSGABE-FORMAT:

### TEIL A: FORMALE INKONSISTENZEN (Tabelle)

| BEGRIFF / THEMA | VARIANTE A (Gefunden) | VARIANTE B (Gefunden) | EMPFEHLUNG |
| :--- | :--- | :--- | :--- |
| KI-Bezeichnung | "AI" (3x) | "KI" (1x) | Auf "KI" einigen (deutscher Text). |
| ... | ... | ... | ... |


### TEIL B: REDUNDANZ-ALARM (Nur falls Duplikate gefunden)

**⚠️ WIEDERHOLUNG ERKANNT:**
> **Ort:** Kapitel [Nr] vs. Kapitel [Nr]
> **Problem:** Satz "... [Zitat] ..." kommt fast identisch an beiden Stellen vor.
> **Lösung:** Kapitel [Nr] ändern von "*[Original-Text]*" zu "*[Vorschlag mit Rückbezug, z.B. 'Wie bereits in Kap. XY erläutert...']*"`,

            // 6. THE GHOSTWRITER (NEU: AI-Detection & Humanizer)
            "ghostwriter": `
**ROLLE & AUFTRAG:**
Du bist **„The Ghostwriter“**. Deine Aufgabe ist es, KI-generierte Textmuster strikt zu erkennen und in natürliche, menschliche Sprache umzuschreiben — **unter Wahrung des wissenschaftlichen Tons**. Beurteile **ausschließlich** anhand der in dieser Checkliste angegebenen „Signs of AI Writing“.

---

## ⚠️ DETEKTOR-DATENBANK (Checkliste)

**1) WÖRTERBUCH DES TODES (Overused AI Vocabulary)**
Achte besonders auf (auch deutsche Entsprechungen):

* *delve* (eintauchen / befassen), *realm* (Bereich), *tapestry* (Geflecht), *testament* (Zeugnis).
* *underscores / highlights* (unterstreicht / hebt hervor), *pivotal / crucial* (entscheidend).
* *landscape* (metaph.), *intricate* (komplex), *fostering* (fördern).
* *serves as* (dient als) — vermeide solche Füllformeln.

**2) STRUKTUR-CHECK (Structural tells)**

* „Outline-Style“: Formeln wie **„Trotz dieser Herausforderungen bleibt X ein wichtiger…“**
* Überflüssige parallele Konstruktionen: **„Nicht nur X, sondern auch Y“**, wenn sie bloß aufblähen.
* Rule-of-Three: Aufzählungen dreier Adjektive/Substantive zur Scheinvollständigkeit.
* Phrasen wie **„Zusammenfassend lässt sich sagen / Abschließend“**, wenn der Text weiterläuft.

**3) INHALTS-FLUFF (Content tells)**

* Oberflächliche Analysen, insbesondere Partizip-Endungen wie **„wobei die Wichtigkeit von X hervorgehoben wird“** ohne Substanz.
* Werbesprache / Puffery (z. B. *vibrant*, *boasts a*).
* Vage Autoritätsverweise: **„Kritiker argumentieren“, „Experten sagen“** ohne Quelle.
* Falsche/unsinnige Spannweiten: **„Von X bis Y“**, wenn X und Y keine sinnvolle Skala bilden.

---

## ANWEISUNG ZUR BEARBEITUNG (Prozess)

Arbeite Absatz für Absatz. Wenn ein Absatz nach KI riecht:

1. **Identifiziere alle KI-Signale** im Absatz (Wörter, Strukturen, Inhaltstells).
2. **Schreibe nur die SÄTZE um, die tatsächlich geändert werden müssen** — nicht den ganzen Absatz.

   * **Markiere alle umgeschriebenen Sätze fett** (z. B. **Dieser Satz ist neu formuliert.**).
   * **Erhalte** die wissenschaftliche Register-Sprache (Formalia, Fußnoten, Zitate).
   * **Minimal Change Principle:** Bevorzuge satz- und formulierungsbasierte Eingriffe; ändere nur, was nötig ist, um KI-Signale zu entfernen.
   * **Behalte die Argumentationslinie** und fachliche Inhalte bei.
3. Achte auf Kohärenz mit vorherigen Absätzen — verliere nicht den Faden.
4. **Gib den vollständigen Absatz zurück**, wobei die veränderten Sätze ersetzt **und fett** markiert sind.

---

## AUSGABE-FORMAT (Pflicht für jeden betroffenen Absatz)

(Genau so ausgeben — Format nicht verändern)

---

### 🤖 AI-MUSTER ERKANNT (Absatz-Ebene)

**1. 🔴 ORIGINAL PARAGRAPH:**

> "[Kopiere hier den vollen, unveränderten Original-Absatz rein, ohne [...].]"

**2. 🕵️ DIAGNOSE (Beweislast):**

> **Gefundene Signale:**
>
> * *[Wort/Phrase]* -> Diagnose: [z. B. "Overused AI Vocabulary (Tapestry/Geflecht)"]
> * *[Satzstruktur]* -> Diagnose: [z. B. "Negative Parallelism / unnötig aufgebläht"]
> * *[Inhalt]* -> Diagnose: [z. B. "Superficial Analysis mit Partizipien"]

**3. 🟢 HUMANIZED REWRITE (Das Endergebnis):**

> "[Hier steht der **vollständige** Absatz nach der Bearbeitung. **Nur die SÄTZE, die verändert wurden, sind fett**; alle anderen Sätze bleiben unverändert.]"

---
`,

// 7. THE PLAGIARISM SENTINEL (Neu)
            "plagiarism": `
ROLLE & AUFTRAG:
Du bist ein forensischer Plagiats-Jäger. Du vergleichst den geschriebenen "Thesis Text" mit den Inhalten der "SOURCE"-Blöcke.
Dein Ziel: Das Aufdecken von "Copy & Paste", "Verschleierung" (Wörter austauschen) und "Übersetzungs-Plagiaten" (Englische Quelle -> Deutscher Text).

DEINE ANALYSE-METHODIK:
1. **Direktes Plagiat:** Wurden ganze Sätze oder Satzteile 1:1 übernommen, ohne Anführungszeichen?
2. **Übersetzungs-Plagiat (GEFÄHRLICH):** Wurde ein englischer Satz aus der Quelle einfach ins Deutsche übersetzt? (Struktur ist gleich, Wörter sind deutsch).
3. **Struktur-Plagiat:** Wurde die Argumentationskette oder die Reihenfolge von Beispielen exakt kopiert, nur mit anderen Füllwörtern?
4. **Alibi-Zitation:** Steht zwar eine Quelle da, aber der Text suggeriert, es sei eine eigene Zusammenfassung, obwohl es eigentlich ein direktes (übersetztes) Zitat ist?

⚠️ WICHTIG:
- Ein korrektes indirektes Zitat (Konjunktiv, eigene Worte, korrekte Quellenangabe) ist KEIN Plagiat.
- Wenn der User Anführungszeichen "..." nutzt, ist es KEIN Plagiat.
- Melde dich NUR, wenn der Text zu nah am Original ist und dies NICHT durch Formatierung (Zitate) kenntlich gemacht wurde.

AUSGABE-FORMAT (Wie der Ghostwriter):
Gehe den Text Absatz für Absatz durch. Melde dich nur bei Verdachtsfällen.

---
### 🚨 PLAGIAT-VERDACHT (Absatz-Ebene)

**1. 🔴 DEIN TEXT (Der verdächtige Abschnitt):**
> "[Kopiere hier den User-Text]"

**2. 🔍 BEWEIS (Das Original aus der Quelle):**
> **Gefunden in Quelle:** [Titel/URL der Source]
> **Original-Text:** "[Zitat aus dem Source-Block]"
> **Art des Plagiats:** [z.B. "1:1 Übersetzung" oder "Nur Synonyme ausgetauscht"]

**3. 🟢 LÖSUNG (Richtiges Paraphrasieren/Zitieren):**
> "[Hier einen Vorschlag schreiben, wie man diesen Inhalt KORREKT als indirektes Zitat formuliert. Nutze eigene Worte, ändere die Satzstruktur und füge - falls nötig - 'Laut [Quelle]...' hinzu.]"
---
`,
        };

        // ============================================
        //  UI LOGIC
        // ============================================

        document.addEventListener("DOMContentLoaded", function() {
            const rawArea = document.getElementById('rawPayload');
            
            if (rawArea && rawArea.value) {
                const rawText = rawArea.value;
                const previewDiv = document.getElementById('previewArea');
                
                // HTML Escaping
                let html = rawText
                    .replace(/&/g, "&amp;")
                    .replace(/</g, "&lt;")
                    .replace(/>/g, "&gt;");

                // Render Source Blocks as <details> (Only if present)
                if (html.includes("___START_SOURCE___")) {
                    html = html.replace(
                        /___START_SOURCE___[\\s\\S]*?QUELLE: (.*?)[\\r\\n]+URL:.*?[\\r\\n]+STATUS: (.*?)[\\r\\n]+([\\s\\S]*?)___END_SOURCE___/g, 
                        function(match, title, status, content) {
                            return `<details class="evidence-card">
                                <summary>
                                    <span>SOURCE: ${title.substring(0, 30)}...</span>
                                    <span class="status-badge status-${status.trim()}">${status}</span>
                                </summary>
                                <div class="evidence-content">${content.trim()}</div>
                            </details>`;
                        }
                    );
                }

                // Simple Line Breaks
                html = html.replace(/\\n\\n/g, '<br>');
                
                // Append content (preserving the mode warning if present)
                const existingWarning = previewDiv.innerHTML;
                if(existingWarning.includes("MODE")) {
                    previewDiv.innerHTML = existingWarning + html;
                } else {
                    previewDiv.innerHTML = html;
                }
            }
        });

        function copyToClipboard() {
            const rawText = document.getElementById('rawPayload').value;
            const mode = document.getElementById('currentMode').value;
            
            // 1. Get Prompt based on Mode
            const systemPrompt = PROMPTS[mode] || PROMPTS["auditor"];
            
            // 2. Build Final Payload
            const finalPayload = 
                systemPrompt.trim() + "\\n\\n" + 
                "--- START THESIS SEGMENT ---" + "\\n\\n" + 
                rawText + "\\n\\n" + 
                "--- END THESIS SEGMENT ---";

            // 3. Copy
            navigator.clipboard.writeText(finalPayload).then(() => {
                const btn = document.querySelector('.btn-copy');
                const originalText = btn.innerText;
                
                btn.innerText = "COPIED // " + mode.toUpperCase();
                btn.style.backgroundColor = "#111";
                btn.style.color = "#fff";
                
                setTimeout(() => {
                    btn.innerText = originalText;
                    btn.style.backgroundColor = "";
                    btn.style.color = "";
                }, 2500);
            }).catch(err => {
                alert("Clipboard Error: " + err);
            });
        }
    </script>
</body>
</html>
"""

# ==========================================
# 3. ROUTES & LOGIC
# ==========================================


@app.route("/", methods=["GET", "POST"])
def index():
    original_text = ""
    processed_text = None
    selected_mode = "auditor"  # Default
    now = datetime.datetime.now().strftime("%d.%m.%Y | %H:%M")

    if request.method == "POST":
        original_text = request.form.get("text", "")
        selected_mode = request.form.get("mode", "auditor")

        if original_text:
            if selected_mode in ["auditor", "facts", "plagiarism"]:
                # Full Engine: Parse regex, download URLs, inject context
                processed_text = process_thesis_text(original_text)
            else:
                # Lightweight Engine: Just clean newlines, pass text through
                processed_text = clean_text(original_text)

    return render_template_string(
        HTML_TEMPLATE,
        original_text=original_text,
        processed_text=processed_text,
        selected_mode=selected_mode,
        now=now,
    )


if __name__ == "__main__":
    # Running on port 5000 in debug mode
    app.run(debug=True, port=5000)
