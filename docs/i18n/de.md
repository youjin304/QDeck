# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Maschinelle Übersetzung. Maßgeblich ist das chinesische Original.


Wählen Sie die Sprache der Benutzeroberfläche unter „Einstellungen → Anzeige & Text → Sprache“ aus. Beim Kopieren einer Anzeige werden in der Liste jeweils die Signalaktualisierungsrate, die Desktop-Auflösung und die Bildwiederholfrequenz-Einstellungsfreigabe für jeden Bildschirm angezeigt. Zur individuellen Anpassung wählen Sie die Erweiterung mit Win + P aus.

Die aktuelle Quellcodeversion ist **QDeck 5.37**。[Typografie, Symbole und Status-Emoticons v3](de/docs/Theme-v3.md) · [Leitfaden zur Erstellung und Kompatibilität von Ebenenthemen](de/docs/Theme-v2.md) · Die Version auf der Download-Seite unterliegt dem Release-Zeichen.

**Quanta Notebook-Konsole eines Drittanbieters · Windows x64**

Sehen Sie sich Temperatur und Lüftergeschwindigkeit an, bearbeiten Sie Lüfterkurven und schalten Sie die Leistungsstufen um. QDeck zeigt Grafikkarten- und Beleuchtungsoptionen nach Firmware-Funktionen an und unterstützt den Export von CSV- und Diagnoseberichten.

[Laden Sie die neueste Version herunter](https://github.com/youjin304/QDeck/releases/latest) · [Datensatz aktualisieren](https://github.com/youjin304/QDeck/releases) · [Feedback-Frage](https://github.com/youjin304/QDeck/issues)

## erstmalige Verwendung

1. **Installationsversion**laufen `QDeckSetup.exe`Befolgen Sie die Anweisungen, um den Installationsort auszuwählen.**Tragbare Version**Vollständige Dekompression `portable.zip`, führe das aus `QDeck.exe`。
2. Öffnen Sie „Übersicht → Gerätedetails“, um das Modell, die Firmware-Version und die identifizierten Funktionen anzuzeigen. Der Standardwert ist beim ersten Start schreibgeschützt und die Lüfter werden von der ursprünglichen Maschine geplant.
3. Wenn Sie den Lüfter übernehmen müssen, beenden Sie zunächst andere Tools zur Geschwindigkeitsanpassung, gehen Sie dann zu „Lüfter → Lüfterplanung“ und wählen Sie „Kurve folgen“. Wenn es nicht aktiviert werden kann, überprüfen Sie die Prüfergebnisse auf dieser Seite.

Beide Distributionen umfassen Python, Qt, Sampler und `ec-probe`. Es ist nicht erforderlich, ein zusätzliches NBFC zu installieren, einen Installationspfad anzugeben oder das ursprüngliche ControlCenter vorzuinstallieren. Für einige Vorgänge sind Administratorrechte erforderlich.

Für die installierte Version können Sie Updates unter „Einstellungen → Über QDeck“ überprüfen und installieren. Für die portable Version beenden Sie bitte das Tray-Programm und entpacken Sie die neue Version vollständig.[Fehlerbehebung beim Start](de/docs/开机自启.md)

### Peripherie- und Tastaturverwaltung

1. Öffnen Sie „Peripheriegeräte → Tastaturverwaltung“. Möglicherweise gibt es mehrere Schnittstellen für die gleiche Tastatur, auch ein Mausempfänger kann in den externen Kandidaten enthalten sein.
2. Klicken Sie auf „Integrierte Tastatur deaktivieren“, lassen Sie QDeck im Vordergrund und drücken Sie innerhalb von 20 Sekunden F8 mit einer externen Tastatur. Nur anerkannte externe Tastaturen können die Überprüfung bestehen. Geräte, die eine vorübergehende Deaktivierung unterstützen, zeigen „Eingebaute Tastatur wiederherstellen“ an.
3. Klicken Sie auf „Wiederherstellen“ oder trennen Sie die neu verifizierte Tastatur oder den Empfänger. Die Überwachung erfolgt auch nach dem Zurückziehen des Fachs und es wird auch beim Verlassen ein Wiederherstellungsversuch unternommen. Wenn der Empfänger nach dem Herunterfahren der kabellosen Tastatur immer noch online ist, stellen Sie ihn bitte manuell wieder her. Bitte behalten Sie die normale Eingabe bei, wenn die Geräteerkennung unklar ist und das System die Deaktivierung nicht unterstützt. Wenn die Wiederherstellung nicht bestätigt wird, aktivieren Sie die Tastatur im Geräte-Manager oder starten Sie neu.
4. „60 Sekunden lang reinigen“ unterbricht alle normalen Tastatureingaben und die Maus kann weiterhin verwendet werden. Sie können auf „Reinigung beenden“ klicken, um die Reinigung im Voraus fortzusetzen. Einige Tastenkombinationen für die Systemsicherheit und Hardware-Fn-Tasten funktionieren möglicherweise weiterhin.

5.36.8 Experimenteller Filtereintrag für die integrierte Tastatur des 911X hinzugefügt. Es wird lediglich mit passender Hardware und einer separat installierten Interception-Umgebung geliefert. Zur Verifizierung ist weiterhin eine externe Tastatur erforderlich. Das Installationspaket enthält keine Treiber. siehe [Testbericht zur 911X-Tastatur](de/docs/911X键盘评估.md)。

### Thema

Importieren Sie die Theme-Datei unter „Einstellungen → Theme und Farbanpassung“. Um Themen zu erstellen und zu teilen, verwenden Sie bitte eine unabhängige [QDeck-Theme-Editor](https://github.com/youjin304/QDeckThemeEditor). Siehe [Leitfaden zur Themenerstellung, Beispiele und Symbolliste](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### Gedächtnislesen

Blau in der Übersicht steht für den physischen Speicher und Gelb für die Windows-Auslagerungsdatei. Die Breite der beiden Abschnitte wird entsprechend ihrer jeweiligen Kapazität zugewiesen, und die dunkleren und helleren Abschnitte zeigen die Nutzung und Restmenge an. Die beiden Elemente werden separat berechnet und die Auslagerungsdateinutzung entspricht nicht dem Systemübermittlungsbetrag. Blaugrün steht für dedizierten Videospeicher. Bewegen Sie den Mauszeiger über die Beschriftung, den Messwert oder die Farbleiste, um Details anzuzeigen.

### Kurvenlesen

Die blauen und grünen Linien der Übersicht zeigen jeweils die letzten 48 Temperaturproben der CPU und GPU, mit den aktuellsten Daten am rechten Ende. Beide Diagramme sind jeweils nach Temperaturbereich skaliert. Bewegen Sie Ihre Maus über das Diagramm, um die Probenahmezeit, die Temperatur und die gemessene Lüftergeschwindigkeit anzuzeigen. Die Lüfterseite schwebt, um den der Temperatur entsprechenden Zielgeschwindigkeitsprozentsatz anzuzeigen, und beim Ziehen wird gleichzeitig der Kontrollpunktwert angezeigt.

Standardmäßig fordert der Hintergrund-Sampling-Prozess Windows auf, den Arbeitssatz zu bereinigen, nachdem das dritte Sampling abgeschlossen ist. Die Abtastfrequenz und die Spezifikationen der Grafikkarte bleiben unverändert, und Speicherseiten können bei Bedarf neu geladen werden. Wenn Sie dieses Verhalten deaktivieren möchten, aktivieren Sie bitte „Arbeitssatz beim Starten des Sampling-Vorgangs beibehalten“ unter „Einstellungen → Speichernutzung“ und starten Sie neu.

### Schnelle Bedienung der Schnittstelle

drücken `Ctrl+K` Die Suchfunktion unterstützt die Eingabe von „Grafikkarte“ oder `xk`, drücken Sie die Eingabetaste, um die Seite zu öffnen. Das kleine Fenster ist auf 1120 × 670 logische Pixel festgelegt und wird automatisch verkleinert und scrollt weiter, wenn der Arbeitsbereich nicht ausreicht. drücken `F11` Um zum Vollbildmodus zu wechseln, drücken Sie `Esc` Kehre zum kleinen Fenster zurück. Sie können die Navigationsvergrößerung separat unter „Einstellungen → Design und Farbe“ deaktivieren oder die Animationen der Benutzeroberfläche deaktivieren.

## Welche Funktionen kann ich auf meinem Computer nutzen?

QDeck liest die von der Quanta-Firmware zurückgegebene SKU und Protokollversion und kombiniert sie dann mit der Funktion zur Beurteilung der Markenkonfiguration. Verschiedene Marken verwenden möglicherweise dieselbe Firmware und Modelle mit demselben Namen verfügen möglicherweise über unterschiedliche Motherboards. Bitte beachten Sie die „Gerätedetails“ und die tatsächlichen Rückleseergebnisse.

| Funktion | Supportumfang |
| --- | --- |
| Temperatur und Geschwindigkeit | Zuerst werden Firmware-Messwerte verwendet. Die Systemüberwachung bleibt verfügbar, wenn die Firmware-Funktionen nicht bestätigt werden können. |
| Originale Einstellung der Lüftergeschwindigkeit | Anerkannt `0x30–0x3F` Die Serie wird durch Protokoll- und Kontrollrechteprüfungen ermöglicht und unterstützt Dual-Lüfter- und Drei-Lüfter-Layouts. |
| Geschwindigkeitsregelung registrieren | Reservieren Sie unabhängige Kanäle für einige alte Firmware, denen die ursprüngliche Schnittstelle zur Geschwindigkeitsregelung fehlt. Es gibt entsprechende Dateien für Thor 911X und Shenzhou S8, und die Steuerung und Rückgabe des S8 muss noch von der tatsächlichen Maschine überprüft werden. |
| Leistungsmodus | Umschaltbare Windows-Power-Lösungen für Büro, Gaming und Wahnsinn. Die Firmware-Verknüpfung muss separat aktiviert und die Überprüfung bestanden werden. Die Obergrenzen für den Stromverbrauch können je nach Plattform variieren. |
| Grafikkartenmodus | Unterstützte Geräte können verfügbare Pfade im „Übersicht → Grafikmodus“ erkennen. Speichern Sie vor dem Wechsel Ihre Arbeit, beenden Sie das Programm, das die unabhängige Anzeige verwendet, und trennen Sie den externen Monitor. Befolgen Sie die Anweisungen zum Neustart und erneuten Test. |
| Peripheriegeräte und Beleuchtung | Unterstützt Touchpad, integrierte Kamera und Tastenkombinationen. Tastatur, Logo und Rücklichter werden unabhängig voneinander erkannt, Helligkeit und Lichteffekte dienen lediglich der Vorschau. 911X und S8 deaktivieren die Software-Lichtsteuerung. |

Die Erkennung des Grafikkartenmodus aktualisiert auf einigen Computern den Firmware-Status und wird erst nach manueller Bestätigung ausgeführt. Die Identifizierung des Maschinenmodells erfolgt durch Offline-Vergleich und es gibt keine Garantie dafür, dass die Hardwaresteuerungen aller Maschinen mit derselben Form überprüft wurden.

## So melden Sie ein Problem

- **neues Modell**　Exportieren Sie das Anpassungspaket unter „Übersicht → Gerätedetails“ und geben Sie die Marke, das komplette Modell und die erwarteten Funktionen an.
- **Ungewöhnliche Temperatur oder Geschwindigkeit**　Exportieren Sie CSV in „Verlauf“ und geben Sie den Zeitpunkt des Auftretens und das Leistungsniveau zu diesem Zeitpunkt an. Nicht erfasste Messwerte bleiben leer.
- **EC-Timeout**　Sehen Sie sich die Probenahmeaufzeichnungen in der Nähe des Ereignisses unter „Übersicht → EC-Diagnose → Temperaturregelungswiedergabe“ an. Exportieren Sie den Bericht unter „Einstellungen → Daten & Diagnose“.

Sie können Feedback über „Einstellungen → Über QDeck → Kontakt zum Autor“ abgeben. Bevor Sie ein öffentliches Problem einreichen, überprüfen Sie bitte den Benutzernamen und den lokalen Pfad im Anhang.

## Technische Dokumentation

[Plattformidentifikation und Firmware-Protokoll](de/docs/固件协议.md) · [Lüfterkurve](de/docs/风扇曲线设计.md) · [Leistungsniveau](de/docs/逆向记录.md) · [Entwickeln und bauen](de/docs/开发与构建.md)

QDeck ist unter der MIT-Lizenz lizenziert. Informationen zur Komponentenlizenzierung von Drittanbietern finden Sie unter [LICENSE](../../LICENSE)。
