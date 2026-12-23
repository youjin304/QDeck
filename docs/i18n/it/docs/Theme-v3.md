# Guida alla prova di tipografia visiva

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Traduzione automatica. Consultare l’originale cinese.

Per favore usatelo insieme [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) e [Editor di temi 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Versione ufficiale. Aggiorna manualmente le build di prova precedenti con lo stesso numero di versione.

1. Importa un tema nell'editor o inizia da un predefinito e dai un nuovo nome alla tua creazione. Fare clic su "Impostazione e controlli".
2. Seleziona "Priorità prestazioni" o "Monitoraggio doppia colonna" per cambiare rapidamente il layout della panoramica. Trascina le due schede di monitoraggio per scambiare le posizioni. Trascinando su una riga esclusiva di informazioni sul dispositivo, modalità prestazioni o scheda grafica e schermo interno verrà scambiata l'intera riga. Puoi anche selezionare una carta e utilizzare i pulsanti sulla destra per spostarla.
3. "Riga singola" sposterà la scheda di monitoraggio selezionata alla riga successiva. È possibile unire le righe di monitoraggio adiacenti. La divisione delle righe potrebbe richiedere il lancio. Il dispositivo di scorrimento della larghezza è valido solo per le schede di monitoraggio affiancate. L'impostazione è un rapporto relativo e il programma principale manterrà la larghezza minima del testo.
4. Regola la spaziatura, gli interruttori e le forme dei punti di controllo della curva. L'annullamento mantiene fino agli ultimi 30 passaggi. Annulla eliminerà tutte le modifiche in questa finestra di dialogo. "Default" reimposta solo la disposizione e la larghezza, mentre "Ripristina tutto" reimposta anche la spaziatura e i controlli. La corrispondenza dei colori e le illustrazioni non sono influenzate.
5. Fai clic su Fine, quindi su "Anteprima pagina intera". Il diagramma schematico a sinistra viene utilizzato per regolare la sequenza. La dimensione effettiva è soggetta alla finestra di simulazione indipendente. Controlla i fan e le impostazioni, disattiva l'anteprima, esporta JSON. Importalo nelle impostazioni del QDeck di supporto → Tema e corrispondenza colori.

## Formato

Eredita [strato v2](Theme-v2.md) e limite di 2 MiB. Aggiorna alla versione intera 3 solo se sono state apportate modifiche alla tipografia o all'aspetto del controllo. layout.rows ha 4–6 righe non vuote. Dispositivo, prestazioni e grafica occupano una riga. CPU, GPU e memoria possono essere combinati. Ogni chiave appare una volta. layout.widths fornisce numeri interi da 2 a 5 per ciascuno dei tre tasti del monitor. Lo spazio è di 4-22 pixel logici, l'interruttore è 0 cerchio, 1 quadrato arrotondato e 2 linee incise e l'indicatore è 0 cerchio, 1 quadrato, 2 diamanti e 3 fiocchi di neve. Rifiuta chiavi sconosciute e carte mancanti. Dopo aver ripristinato tutto e completato, v2 viene esportato con livelli e v1 viene esportato senza livelli.

Attualmente solo le schede panoramiche supportano la composizione. Altre pagine mantengono la loro struttura originale. I nodi interruttore e ventola vengono disegnati dal programma principale senza modificarne la logica. Il pacchetto del tema non dispone di alcuna iniezione di controllo, scripting, coordinate assolute o funzionalità di caricamento di risorse esterne.


## Espressioni e status

Apri "Impostazione e controlli → Emoticon di stato" e seleziona prima Ufficio, Gioco, Furious, Accendi o Spegni. Fai clic su "Importa immagine" per selezionare un file locale oppure seleziona un livello di carattere esistente dal menu a discesa e fai clic su "Riutilizza livello". Dopo averle configurate una alla volta, fai clic su "Salva emoticon → Fine → Anteprima pagina intera". Non è necessario caricare sul Web. Nelle dimensioni piccole, si consiglia di utilizzare avatar grandi con sfondi trasparenti e mantenere lo stesso centro in ogni posa.

- La modalità Prestazioni supporta PNG o GIF da 1 a 6 fotogrammi, visualizza 24 pixel logici, ha un intervallo di loop uniforme di 160 millisecondi e non mantiene il ritardo GIF originale. Verrà riprodotto solo quando è selezionato e visibile e l'animazione dell'interfaccia è abilitata. Visualizza il primo fotogramma dopo aver disattivato l'animazione.
- Lo switch supporta solo immagini statiche, visualizzando 14 pixel logici. I diagrammi di stato hanno la precedenza sulle incisioni. Quando non è impostata alcuna immagine, viene utilizzata la forma propria del controllo.
- Massimo 4 MiB per file, 512 su un lato per i GIF e 2048 su un lato per i PNG. Le GIF extra lunghe devono essere accorciate in anticipo. L'editor non fornisce funzionalità di disegno fotogramma per fotogramma.
- layout.faces utilizza PowerSaving, Game, HighPerformance, switch_on, switch_off come tasti. Il valore è un array di fotogrammi non vuoto, che cambia solo un fotogramma, Base64 standard di 48 × 48 pixel RGBA8888 per fotogramma. Il programma principale legge solo pixel a lunghezza fissa e non decodifica le GIF.



## Sostituisci icone e testo nascosto

Inserisci "Impostazione e controlli → Icone e testo". Seleziona "Icona originale + decorazione destra", "Sostituisci icona originale con carattere" o "Utilizza solo icona originale" rispettivamente per CPU, GPU e memoria. Puoi selezionare per nascondere il titolo e passare il mouse sull'icona per visualizzare il nome. L'immagine sostitutiva utilizza l'area corrispondente "Carattere e trama", la dimensione dell'icona è limitata a 24–42 pixel logici e l'opacità è minima del 50%. Fallback alle icone integrate se manca l'immagine.

Seleziona Mostra solo le icone nella barra laterale per comprimere la barra laterale per impostazione predefinita ed espanderla comunque tramite il pulsante del menu. Il modello della barra laterale può essere modificato in "Icone e popup". Quando la modalità prestazione visualizza solo le espressioni, il primo fotogramma viene visualizzato per gli elementi non selezionati e il testo viene conservato per le immagini mancanti. Allarmi, temperature, stati, valori e istruzioni operative vengono mantenuti. Per impostare icone e testo, è necessario fare clic su Salva modalità di visualizzazione e quindi su Fine.

layout.headers deve contenere CPU, GPU, memoria. 0, 1 e 2 sono rispettivamente icone affiancate, sostitutive e originali e aggiungere 3 significa nascondere il titolo. nav_icons e mode_icons sono valori booleani che controllano il testo della barra laterale e del pulsante delle prestazioni. Il vecchio tema rimane invariato.

## Selezione

Aggiorna entrambe le app. Nel layout imposta la selezione per navigazione, impostazioni e pulsanti segmentati. I profili delle ventole usano le icone delle prestazioni. Per le versioni precedenti ripristina lo stile predefinito e rimuovi le nuove icone.

0 = Predefinito · 1 = Riempimento · 2 = Bordo · 3 = Pillola

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
