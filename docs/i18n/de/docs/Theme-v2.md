# Anleitung zur Erstellung von Ebenenthemen

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Maschinelle Übersetzung. Maßgeblich ist das chinesische Original.

[QDeck 5.37 Quellcode](https://github.com/youjin304/QDeck) mit [Quellcode des Theme-Editors 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Geteilt qdeck_theme_pack.py. Die ältere Version des Programms auf der Download-Seite unterstützt nur v1.

1. Öffnen Sie die Vorlage im Editor, geben Sie den Namen ein und überprüfen Sie die hellen bzw. dunklen Farben. Beide Modi nutzen eine Reihe transparenter Materialien gemeinsam.
2. Geben Sie „Zeichen und Texturen“ ein, wählen Sie einen Bereich aus und importieren Sie ein transparentes PNG. Unterstützt das gesamte Bild oder ein Triptychon gleichbreiter Bilder. Es wird empfohlen, jedes Bild mit 320 × 320 Pixeln und etwa 5 % Leerraum auf allen Seiten vorzubereiten. Eingabe bis zu 32 MiB, 4096 pro Seite, insgesamt 8 Millionen Pixel.
3. Passen Sie die Größe, Ausrichtung und Deckkraft innerhalb des Bereichs an und klicken Sie auf „Fertig“. Bereiche ohne Ebenen werden automatisch ausgeblendet. Die Ausrichtung nach links und rechts innerhalb eines Bereichs mit fester Breite kann den gleichen Effekt haben. Die Kachelebene passt lediglich den Zeitraum und die Transparenz an. Verwenden Sie „Symbole und Pop-ups“, um kleine Symbole zu ersetzen. Es wird empfohlen, leicht erkennbare Funktionsumrisse beizubehalten.
4. Platzieren Sie den vertrauenswürdigen QDeck 5.37-Portable-Versionsordner QDeck neben dem Editorprogramm. Im Verzeichnis sollte sich QDeck.exe befinden. Klicken Sie auf „Ganzseitenvorschau“, um zwischen sechs Seiten zu wechseln, Hover-, Press- und Popup-Fenster zu aktivieren. Preview wird mit --sim und einer separaten temporären Konfiguration gestartet, die nach dem Schließen das temporäre Verzeichnis QDeckPreview-* bereinigt. Die kleinen Karten im Editor zeigen Farbabstimmung und Miniaturansichten an, und das endgültige Layout unterliegt der ganzseitigen Vorschau.
5. Exportieren Sie JSON und importieren Sie es in den QDeck-Einstellungen → Design und Farbanpassung. Behalten Sie die ursprünglichen PNG-Projektressourcen. Um eine ältere Version zu verwenden, exportieren Sie v1, nachdem Sie alle Ebenen entfernt haben. Abbildungen Dritter bedürfen einer gesonderten Genehmigungsbestätigung.

## Datenkonvention

v2 erbt den Namen, die Helligkeit, die Dunkelheit, die Symbole und den Stil von v1, setzt die Version auf eine Ganzzahl 2 und fügt ein Ebenenobjekt hinzu. Die Tasten beschränken sich auf Schiene, CPU, GPU, Speicher, Lüfter, Tastatur, Verlauf, Einstellungen, Hilfe, Popup und Kachel, die wiederum Navigation, drei Übersichtskarten, Lüfter, Tastatur, Verlauf, Einstellungen, Beschreibung, Meldungsfeld und Hintergrundkachel entsprechen. Jedes Element muss genau die folgenden vier Felder enthalten.

|Feld|Einschränkung|
|---|---|
|image|160 × 160 RGBA8888, Zeile für Zeile beginnend von oben links, kein Dateiheader, Standard Base64, kann nicht vollständig transparent sein|
|size|Ganzzahl 20–200, Einheit ist logisches Pixel, begrenzt durch den verfügbaren Platz des Steuerelements|
|opacity|Ganzzahl 1–100, tatsächliche Kachelung bis zu 13 %|
|align|Ganzzahl 0 links, 1 Mitte, 2 rechts, Kachelung ignoriert|

Dateien können bis zu 256 KiB für Version 1 und 2 MiB für Version 2 groß sein. QPixmap wird nach der Überprüfung der Bare-Pixel-Festlänge im Speicher generiert. Das Design akzeptiert keine Skripte, externen Pfade oder benutzerdefinierten QSS. Ungültige Importe werden abgelehnt und beschädigte Elemente in der Konfiguration werden übersprungen. Die kachellose Version 2 verwendet Punktmuster. Der Navigationsauswahleffekt wird dynamisch vererbt und der Animationstimer wird nicht für statische Materialien erstellt. Fenstersystemschaltflächen, beliebige Layouts, ein Neun-Quadrat-Raster und Land-für-Staat-Karten sind noch nicht verfügbar.

Das Hauptprogramm bereitet Abhängigkeiten gemäß den Warehouse-Dokumenten/Entwicklung und Konstruktion.md vor und führt python -m PyInstaller qdeck_520.spec aus. Der Editor installiert „requirements.txt“ gemäß README und führt python -m PyInstaller QDeckThemeEditor.spec aus. Führen Sie die Tests python -m unittest discover -s jeweils für die beiden Warehouses aus.
