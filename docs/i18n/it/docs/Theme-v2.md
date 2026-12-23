# Guida alla creazione del tema dei livelli

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Traduzione automatica. Consultare l’originale cinese.

[Codice sorgente QDeck 5.37](https://github.com/youjin304/QDeck) con [Codice sorgente dell'editor dei temi 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Qdeck_theme_pack.py condiviso. La versione precedente del programma nella pagina di download supporta solo la versione v1.

1. Apri il modello nell'editor, inserisci il nome e controlla rispettivamente i colori chiari e scuri. Entrambe le modalità condividono una serie di materiali trasparenti.
2. Inserisci "Caratteri e trame", seleziona un'area e importa un PNG trasparente. Supporta l'immagine intera o quella di un trittico di immagini di uguale larghezza. Si consiglia di preparare ciascun fotogramma a 320 × 320 pixel con circa il 5% di spazio bianco su tutti i lati. Ingresso fino a 32 MiB, 4096 per lato, 8 milioni di pixel in totale.
3. Regola le dimensioni, l'allineamento e l'opacità all'interno dell'area e fai clic su Fine. Le aree senza livelli vengono automaticamente compresse. L'allineamento a sinistra e a destra all'interno di un'area a larghezza fissa può avere lo stesso effetto. Il livello di piastrellatura regola solo il periodo e la trasparenza. Utilizzare "Icone e popup" per sostituire le icone piccole e si consiglia di mantenere schemi funzionali facilmente identificabili.
4. Posiziona la cartella della versione portatile QDeck 5.37 affidabile QDeck accanto al programma editor. Dovrebbe esserci QDeck.exe nella directory. Fai clic su "Anteprima pagina intera" per passare da una pagina all'altra, controllare il passaggio del mouse, premere e le finestre pop-up. L'anteprima viene avviata con --sim e una configurazione temporanea separata, che pulisce la directory temporanea QDeckPreview-* dopo la chiusura. Le schede piccole nell'editor mostrano la corrispondenza dei colori e le miniature e il layout finale è soggetto all'anteprima a pagina intera.
5. Esporta JSON e importa in Impostazioni QDeck → Tema e corrispondenza colori. Conserva le risorse del progetto PNG originale. Per utilizzare una versione precedente, esporta v1 dopo aver rimosso tutti i livelli. Le illustrazioni di terze parti richiedono una conferma di autorizzazione separata.

## Convenzione sui dati

v2 eredita il nome, chiaro, scuro, icone e stile di v1, imposta la versione su un numero intero 2 e aggiunge un oggetto livelli. I tasti sono limitati a guida, CPU, GPU, memoria, ventole, tastiera, cronologia, impostazioni, guida, popup e riquadro, che a loro volta corrispondono a navigazione, tre schede panoramiche, ventole, tastiera, cronologia, impostazioni, descrizione, finestra di messaggio e riquadro di sfondo. Ciascun elemento deve contenere esattamente i seguenti quattro campi.

|Campo|vincolo|
|---|---|
|image|160 × 160 RGBA8888, riga per riga partendo da in alto a sinistra, senza intestazione file, Base64 standard, non può essere completamente trasparente|
|size|Intero 20–200, l'unità è il pixel logico, limitato dallo spazio disponibile del controllo|
|opacity|Intero 1–100, affiancamento effettivo fino al 13%|
|align|Intero 0 a sinistra, 1 al centro, 2 a destra, affiancamento ignorato|

I file possono pesare fino a 256 KiB per v1 e 2 MiB per v2. QPixmap viene generato in memoria dopo la verifica della lunghezza fissa dei pixel nudi. Il tema non accetta script, percorsi esterni o QSS personalizzati. Le importazioni non valide vengono rifiutate e gli elementi danneggiati nella configurazione vengono ignorati. Il v2 senza piastrelle utilizza modelli di punti. L'effetto di selezione della navigazione viene ereditato dinamicamente e il timer dell'animazione non viene creato per i materiali statici. I pulsanti del sistema di finestre, i layout arbitrari, la griglia a nove quadrati e le mappe stato per stato non sono ancora disponibili.

Il programma principale prepara le dipendenze in base a warehouse docs/development e Construction.md ed esegue python -m PyInstaller qdeck_520.spec. L'editor installa i requisiti.txt secondo README ed esegue python -m PyInstaller QDeckThemeEditor.spec. Esegui python -m unittest discover -s test rispettivamente sui due magazzini.
