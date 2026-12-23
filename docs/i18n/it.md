# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Traduzione automatica. Consultare l’originale cinese.


Selezionare la lingua dell'interfaccia in "Impostazioni → Display e testo → Lingua". Quando si copia uno schermo, l'elenco visualizzerà rispettivamente la frequenza di aggiornamento del segnale, la risoluzione del desktop e la condivisione delle impostazioni della frequenza di aggiornamento di ciascuno schermo. Per regolare individualmente, seleziona l'estensione con Win + P.

L'attuale versione del codice sorgente è **QDeck 5.37**。[Tipografia, icone ed emoticon di stato v3](it/docs/Theme-v3.md) · [Guida alla creazione e alla compatibilità dei temi dei livelli](it/docs/Theme-v2.md) · La versione nella pagina di download è soggetta al marchio Release.

**Console di terze parti di Quanta Notebook · Windows x64**

Visualizza la temperatura e la velocità della ventola, modifica le curve della ventola e cambia le prestazioni. QDeck visualizza la scheda grafica e le opzioni di illuminazione in base alle funzionalità del firmware e supporta l'esportazione di CSV e report diagnostici.

[Scarica la versione più recente](https://github.com/youjin304/QDeck/releases/latest) · [Aggiorna registro](https://github.com/youjin304/QDeck/releases) · [Domanda di feedback](https://github.com/youjin304/QDeck/issues)

## primo utilizzo

1. **Versione di installazione**correre `QDeckSetup.exe`, seguire le istruzioni per selezionare il percorso di installazione.**Versione portatile**Decompressione completa `portable.zip`, esegui il `QDeck.exe`。
2. Aprire "Panoramica → Dettagli dispositivo" per visualizzare il modello, la versione firmware e le funzioni identificate. L'impostazione predefinita è di sola lettura al primo avvio e le ventole vengono programmate dalla macchina originale.
3. Se è necessario controllare la ventola, uscire prima dagli altri strumenti di regolazione della velocità, quindi andare su "Ventola → Programmazione ventola" e selezionare "Segui curva". Se non può essere abilitato, controlla i risultati del controllo in questa pagina.

Entrambe le distribuzioni includono Python, Qt, campionatori e `ec-probe`. Non è necessario installare un NBFC aggiuntivo, specificare un percorso di installazione o preinstallare il ControlCenter originale. Alcune operazioni richiedono privilegi di amministratore.

Per la versione installata, puoi controllare e installare gli aggiornamenti in "Impostazioni → Informazioni su QDeck". Per la versione portatile, uscire dal programma della barra delle applicazioni e decomprimere completamente la nuova versione.[Risoluzione dei problemi all'avvio](it/docs/开机自启.md)

### Gestione periferiche e tastiera

1. Apri "Periferiche → Gestione tastiera". Potrebbero esserci più interfacce per la stessa tastiera e nei candidati esterni potrebbe essere incluso anche un ricevitore per il mouse.
2. Fai clic su "Disabilita tastiera integrata", mantieni QDeck in primo piano e premi F8 con una tastiera esterna entro 20 secondi. Solo le tastiere esterne riconosciute possono superare la verifica. I dispositivi che supportano la disattivazione temporanea visualizzeranno "Ripristina tastiera integrata".
3. Fai clic su Ripristina o scollega la tastiera o il ricevitore appena verificati. Continuerà a monitorare dopo aver retratto il vassoio e tenterà anche di ripristinarlo all'uscita. Se il ricevitore è ancora online dopo lo spegnimento della tastiera wireless, ripristinarlo manualmente. Si prega di mantenere l'input normale quando il riconoscimento del dispositivo non è chiaro e il sistema non supporta la disabilitazione. Se il ripristino non viene confermato, abilitare la tastiera in Gestione dispositivi o riavviare.
4. "Pulisci per 60 secondi" sospende tutti i normali input da tastiera ed è ancora possibile utilizzare il mouse. È possibile fare clic su "Termina pulizia" per riprendere in anticipo. Alcune combinazioni di tasti di sicurezza del sistema e tasti Fn hardware potrebbero continuare a funzionare.

5.36.8 Aggiunta voce filtro sperimentale per tastiera integrata 911X. Viene fornito solo con l'hardware corrispondente e un ambiente di intercettazione installato separatamente. Per la verifica è comunque necessaria una tastiera esterna. Il pacchetto di installazione non contiene driver. vedere [Recensione della tastiera 911X](it/docs/911X键盘评估.md)。

### Argomento

Importa il file del tema in "Impostazioni → Corrispondenza temi e colori". Per creare e condividere temi, utilizza un file indipendente [Editor di temi QDeck](https://github.com/youjin304/QDeckThemeEditor). Vedi [Guida alla creazione del tema, esempi ed elenco di icone](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### lettura della memoria

Il blu nella panoramica rappresenta la memoria fisica e l'ambra rappresenta il file di paging di Windows. La larghezza delle due sezioni è assegnata in base alle rispettive capacità, e le sezioni più scure e più chiare indicano l'usato e il rimanente. I due elementi vengono calcolati separatamente e l'utilizzo del file di paging non è uguale alla quantità di invio al sistema. Teal rappresenta la memoria video dedicata. Passa il mouse sopra l'etichetta, la lettura o la barra dei colori per visualizzare i dettagli.

### Lettura della curva

Le linee blu e verdi della panoramica mostrano rispettivamente gli ultimi 48 campioni di temperatura della CPU e della GPU, con i dati più recenti all'estremità destra. Entrambi i grafici sono scalati in base all'intervallo di temperatura. Sposta il mouse sul grafico per visualizzare il tempo di campionamento, la temperatura e la velocità della ventola misurata. La pagina fan si libra per visualizzare la percentuale di velocità target corrispondente alla temperatura e il valore del punto di controllo viene visualizzato contemporaneamente durante il trascinamento.

Per impostazione predefinita, il processo di campionamento in background richiede a Windows di pulire il working set al termine del terzo campionamento. La frequenza di campionamento e le specifiche della scheda grafica rimangono invariate e le pagine di memoria possono essere ricaricate secondo necessità. Se desideri disattivare questo comportamento, seleziona "Preserva il set di lavoro all'avvio del processo di campionamento" in "Impostazioni → Utilizzo memoria" e riavvia.

### Funzionamento rapido dell'interfaccia

premere `Ctrl+K` La funzione di ricerca supporta l'immissione di "scheda grafica" o `xk`, premere Invio per aprire la pagina. La piccola finestra è fissa su 1120 × 670 pixel logici e si restringerà automaticamente e manterrà lo scorrimento quando l'area di lavoro è insufficiente. premere `F11` Per passare allo schermo intero, premere `Esc` Ritorna alla piccola finestra. Puoi disattivare l'ingrandimento della navigazione separatamente in "Impostazioni → Tema e colore Colore" o disattivare le animazioni dell'interfaccia.

## Quali funzioni posso utilizzare sul mio computer?

QDeck legge lo SKU e la versione del protocollo restituiti dal firmware Quanta, quindi li combina con la funzione di giudizio sulla configurazione del marchio. Marche diverse potrebbero utilizzare lo stesso firmware e i modelli con lo stesso nome potrebbero avere schede madri diverse. Fare riferimento ai "Dettagli del dispositivo" e ai risultati effettivi della rilettura.

| Funzione | Ambito di supporto |
| --- | --- |
| Temperatura e velocità | Le letture del firmware vengono utilizzate per prime. Il monitoraggio del sistema rimane disponibile quando le funzionalità del firmware non possono essere confermate. |
| Regolazione originale della velocità della ventola | Riconosciuto `0x30–0x3F` La serie è abilitata dal protocollo e dai controlli dei diritti di controllo e supporta layout a doppia e tre ventole. |
| Registrare il controllo della velocità | Riserva canali indipendenti per alcuni vecchi firmware a cui manca l'interfaccia di controllo della velocità originale. Esistono file corrispondenti per Thor 911X e Shenzhou S8 e il controllo e la restituzione dell'S8 devono ancora essere verificati dalla macchina reale. |
| Modalità prestazioni | Soluzioni di alimentazione Windows commutabili per ufficio, giochi e follia. Il collegamento del firmware deve essere abilitato separatamente e aver superato la verifica. I limiti di consumo energetico possono variare a seconda della piattaforma. |
| Modalità scheda grafica | I dispositivi supportati possono rilevare i percorsi disponibili in "Panoramica → Modalità grafica". Prima di cambiare, salva il tuo lavoro, esci dal programma che utilizza il display indipendente e scollega il monitor esterno. Seguire le istruzioni per riavviare e ripetere il test. |
| Periferiche e illuminazione | Supporta touchpad, fotocamera integrata e tasti di scelta rapida. La tastiera, il logo e le luci posteriori vengono riconosciuti in modo indipendente e la luminosità e gli effetti luminosi vengono utilizzati solo per l'anteprima. 911X e S8 disabilitano il controllo della luce tramite software. |

Il rilevamento della modalità della scheda grafica aggiornerà lo stato del firmware su alcune macchine e verrà eseguito solo dopo la conferma manuale. L'identificazione del modello della macchina viene effettuata tramite confronto offline e non vi è alcuna garanzia che i controlli hardware di tutte le macchine con lo stesso stampo siano stati verificati.

## Come segnalare un problema

- **nuovo modello**　Esportare il pacchetto di adattamento in "Panoramica → Dettagli dispositivo" e indicare la marca, il modello completo e le funzioni previste.
- **Temperatura o velocità anomale**　Esporta CSV in "Cronologia" e indica l'ora in cui si è verificato e il livello di prestazione in quel momento. Le letture non effettuate verranno lasciate in bianco.
- **Timeout EC**　Visualizzare i record di campionamento vicini all'evento in "Panoramica → Diagnosi EC → Riproduzione controllo temperatura". Esporta il rapporto in "Impostazioni → Dati e diagnostica".

Puoi fornire feedback tramite "Impostazioni → Informazioni su QDeck → Contatta l'autore". Prima di inviare un problema pubblico, controlla il nome utente e il percorso locale nell'allegato.

## Documentazione tecnica

[Identificazione della piattaforma e protocollo firmware](it/docs/固件协议.md) · [curva del ventilatore](it/docs/风扇曲线设计.md) · [Livello di prestazione](it/docs/逆向记录.md) · [Sviluppare e costruire](it/docs/开发与构建.md)

QDeck è concesso in licenza con la licenza MIT. Per la licenza dei componenti di terze parti, vedere [LICENSE](../../LICENSE)。
