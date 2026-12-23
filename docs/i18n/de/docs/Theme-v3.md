# Leitfaden zum Testen visueller Typografie

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Maschinelle Übersetzung. Maßgeblich ist das chinesische Original.

Bitte verwenden Sie es zusammen [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) und [Theme-Editor 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Offizielle Version. Bitte aktualisieren Sie die früheren Testversionen manuell mit derselben Versionsnummer.

1. Importieren Sie ein Thema im Editor oder beginnen Sie mit einer Voreinstellung und geben Sie Ihrer Kreation einen neuen Namen. Klicken Sie auf „Satz und Steuerelemente“.
2. Wählen Sie „Leistungspriorität“ oder „Zweispaltige Überwachung“, um das Übersichtslayout schnell zu wechseln. Ziehen Sie die beiden Überwachungskarten, um die Positionen zu tauschen. Durch Ziehen in eine exklusive Zeile mit Geräteinformationen, Leistungsmodus oder Grafikkarte und internem Bildschirm wird die gesamte Zeile vertauscht. Sie können auch eine Karte auswählen und mit den Schaltflächen rechts verschieben.
3. „Einzelne Zeile“ verschiebt die ausgewählte Überwachungskarte in die nächste Zeile. Benachbarte Überwachungszeilen können zusammengeführt werden. Bei der Zeilenaufteilung kann ein Rollen erforderlich sein. Der Breitenregler gilt nur für nebeneinander angeordnete Überwachungskarten. Die Einstellung ist ein relatives Verhältnis und das Hauptprogramm behält die Mindestbreite des Textes bei.
4. Passen Sie Abstände, Schalter und Kurvenkontrollpunktformen an. Beim Rückgängigmachen werden die letzten 30 Schritte beibehalten. Mit „Abbrechen“ werden alle Änderungen in diesem Dialogfeld verworfen. „Standard“ setzt nur die Anordnung und Breite zurück, und „Alle wiederherstellen“ setzt auch die Abstände und Steuerelemente zurück. Farbabstimmung und Abbildungen bleiben davon unberührt.
5. Klicken Sie auf „Fertig“ und dann auf „Ganzseitenvorschau“. Das schematische Diagramm auf der linken Seite dient zur Anpassung der Reihenfolge. Die tatsächliche Größe unterliegt dem unabhängigen Simulationsfenster. Überprüfen Sie Lüfter und Einstellungen, deaktivieren Sie die Vorschau und exportieren Sie JSON. Importieren Sie es in den Einstellungen des unterstützenden QDeck → Theme und Farbanpassung.

## Formatieren

Erben [v2-Ebene](Theme-v2.md) und 2 MiB-Kappe. Führen Sie ein Upgrade auf Integer-Version 3 nur durch, wenn Änderungen an der Typografie oder am Erscheinungsbild des Steuerelements vorgenommen werden. layout.rows hat 4–6 nicht leere Zeilen. Gerät, Leistung und Grafik belegen eine Zeile. CPU, GPU und Speicher können kombiniert werden. Jeder Schlüssel erscheint einmal. layout.widths gibt Ganzzahlen von 2–5 für jede der drei Monitortasten an. Die Lücke beträgt 4–22 logische Pixel, der Schalter ist 0 Kreis, 1 abgerundetes Quadrat und 2 gravierte Linien und die Markierung ist 0 Kreis, 1 Quadrat, 2 Raute und 3 Schneeflocke. Unbekannte Schlüssel und fehlende Karten ablehnen. Nachdem alles wiederhergestellt und abgeschlossen wurde, wird Version 2 mit Ebenen und Version 1 ohne Ebenen exportiert.

Derzeit unterstützen nur Übersichtskarten den Schriftsatz. Andere Seiten behalten ihre ursprüngliche Struktur. Die Schalter- und Lüfterknoten werden vom Hauptprogramm gezeichnet, ohne ihre Logik zu ändern. Das Themenpaket verfügt nicht über Funktionen zur Steuerungsinjektion, Skripterstellung, absoluten Koordinaten oder zum Laden externer Ressourcen.


## Ausdrücke und Status

Öffnen Sie „Satz und Steuerelemente → Status-Emoticons“ und wählen Sie zunächst „Office“, „Spiel“, „Furious“, „Einschalten“ oder „Ausschalten“. Klicken Sie auf „Bild importieren“, um eine lokale Datei auszuwählen, oder wählen Sie eine vorhandene Zeichenebene aus dem Dropdown-Menü aus und klicken Sie auf „Ebene erneut verwenden“. Klicken Sie nach dem Einrichten nacheinander auf „Emoticon speichern → Fertig → Ganzseitige Vorschau“. Kein Hochladen ins Internet erforderlich. Bei kleinen Größen wird empfohlen, große Avatare mit transparentem Hintergrund zu verwenden und in jeder Pose den gleichen Mittelpunkt beizubehalten.

- Der Leistungsmodus unterstützt PNG oder GIF mit 1–6 Bildern, zeigt 24 logische Pixel an, hat ein einheitliches Schleifenintervall von 160 Millisekunden und behält die ursprüngliche GIF-Verzögerung nicht bei. Es wird nur abgespielt, wenn es ausgewählt und sichtbar ist und die Schnittstellenanimation aktiviert ist. Zeigt das erste Bild nach dem Ausschalten der Animation an.
- Der Switch unterstützt nur statische Bilder mit einer Anzeige von 14 logischen Pixeln. Zustandsdiagramme haben Vorrang vor Gravuren. Wenn kein Bild festgelegt ist, wird die eigene Form des Steuerelements verwendet.
- Maximal 4 MiB pro Datei, 512 pro Seite für GIFs und 2048 pro Seite für PNGs. Überlange GIFs müssen vorab gekürzt werden. Der Editor bietet keine Funktion zum bildweisen Zeichnen.
- layout.faces verwendet PowerSaving, Game, HighPerformance, switch_on, switch_off als Schlüssel. Value ist ein nicht leeres Frame-Array, das nur einen Frame umschaltet, standardmäßig Base64 mit 48 × 48 RGBA8888-Pixeln pro Frame. Das Hauptprogramm liest nur Pixel fester Länge und dekodiert keine GIFs.



## Ersetzen Sie Symbole und versteckten Text

Geben Sie „Satz und Steuerelemente → Symbole und Text“ ein. Wählen Sie „Original-Symbol + rechte Dekoration“, „Original-Symbol durch Zeichen ersetzen“ oder „Nur Original-Symbol verwenden“ für CPU, GPU und Speicher. Sie können den Titel ausblenden und mit der Maus über das Symbol fahren, um den Namen anzuzeigen. Das Ersatzbild verwendet den entsprechenden Bereich „Charakter und Textur“, die Symbolgröße ist auf 24–42 logische Pixel begrenzt und die Deckkraft beträgt mindestens 50 %. Fallback auf integrierte Symbole, wenn das Bild fehlt.

Aktivieren Sie „Nur Symbole in der Seitenleiste anzeigen“, um die Seitenleiste standardmäßig zu reduzieren und sie dennoch über die Menüschaltfläche zu erweitern. Das Seitenleistenmuster kann unter „Symbole und Pop-ups“ geändert werden. Wenn im Leistungsmodus nur Ausdrücke angezeigt werden, wird der erste Frame für nicht ausgewählte Elemente angezeigt und der Text für fehlende Bilder bleibt erhalten. Alarme, Temperaturen, Zustände, Werte und Bedienungsanleitungen bleiben erhalten. Um Symbole und Text festzulegen, müssen Sie auf „Anzeigemodus speichern“ und dann auf „Fertig stellen“ klicken.

„layout.headers“ muss CPU, GPU und Speicher enthalten. 0, 1 und 2 sind Nebeneinander-, Ersatz- bzw. Originalsymbole, und das Hinzufügen von 3 bedeutet, dass der Titel ausgeblendet wird. nav_icons und mode_icons sind boolesche Werte, die den Text der Seitenleiste und der Leistungsschaltfläche steuern. Das alte Thema bleibt unverändert.

## Auswahl

Beide Apps aktualisieren. Im Layout lässt sich die Auswahl für Navigation, Einstellungen und Segmente gestalten. Lüfterprofile nutzen die Leistungssymbole. Für ältere Builds den Standard wählen und neue Symbole entfernen.

0 = Standard · 1 = Füllung · 2 = Umriss · 3 = Kapsel

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
