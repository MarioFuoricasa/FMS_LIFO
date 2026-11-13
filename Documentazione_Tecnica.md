# **2. DOCUMENTAZIONE_TECNICA.md – Versione per sviluppatori**

# **PMV LIFO – Documentazione tecnica**

Architettura, modello dati, logica applicativa e indicazioni per lo sviluppo

**Versione di riferimento: 4.0.2**

## **1. Descrizione del progetto**

PMV LIFO è un'applicazione desktop sviluppata in Python per la gestione delle operazioni finanziarie e il calcolo delle plusvalenze e minusvalenze attraverso il metodo LIFO.

L'applicazione utilizza:

- Python per la logica applicativa.
    
- Tkinter e ttk per l'interfaccia grafica.
    
- SQLite per la persistenza dei dati.
    
- `Decimal` per i calcoli monetari e quantitativi.
    
- Il modulo `csv` per importazione ed esportazione.
    
- HTML per la generazione dei documenti destinati alla stampa e alla consultazione.
    

L'obiettivo progettuale è mantenere l'applicazione autonoma, portabile e utilizzabile senza la necessità di installare un database server.

## **2. Architettura generale**

L'applicazione è attualmente organizzata in un singolo programma Python.

Le principali aree funzionali sono:

|Area|Responsabilità|
|---|---|
|Interfaccia grafica|Gestione delle finestre, form, tabelle e comandi|
|Data access|Accesso al database SQLite|
|Logica LIFO|Ricostruzione dei lotti e calcolo delle vendite|
|Import/export|Lettura e scrittura di file CSV/TSV|
|Reporting|Riepiloghi annuali e dettagli analitici|
|Backup|Salvataggio e ripristino del database|

Per le evoluzioni future è consigliabile separare queste responsabilità in moduli distinti, mantenendo indipendente il motore di calcolo dall'interfaccia grafica.

## **3. Tecnologie utilizzate**

|Tecnologia|Utilizzo|
|---|---|
|Python 3|Linguaggio principale|
|Tkinter / ttk|GUI desktop|
|SQLite|Database locale|
|`sqlite3`|Accesso al database|
|`decimal.Decimal`|Precisione dei calcoli|
|`csv`|Importazione ed esportazione|
|HTML|Report stampabili|
|`pathlib`|Gestione dei percorsi|
|`datetime`|Gestione delle date|

L'applicazione utilizza principalmente la libreria standard Python e non richiede dipendenze Python esterne per le funzionalità principali.

## **4. Modello operativo**

Le operazioni sono identificate da un ID e contengono informazioni quali:

- Data operazione.
    
- Causale descrittiva.
    
- Descrizione del titolo.
    
- Codice ISIN.
    
- Tipo di operazione.
    
- Quantità.
    
- Divisa.
    
- Prezzo unitario.
    
- Totale netto nella divisa originaria.
    
- Totale comprensivo di commissioni.
    
- Controvalore in euro.
    

Le causali operative sono suddivise in due gruppi.

**Operazioni che partecipano al calcolo LIFO**

|Codice|Descrizione|Effetto|
|---|---|---|
|A|Acquisto|Crea un lotto|
|E|Entrata|Crea un lotto|
|C|Carico|Crea un lotto|
|V|Vendita|Consuma lotti e calcola il risultato|
|S|Scarico|Consuma lotti senza realizzare plus/minusvalenza|

**Operazioni informative**

|Codice|Descrizione|Effetto|
|---|---|---|
|I|Interessi attivi|Informazione separata|
|D|Dividendi|Informazione separata|
|XC|Carico valuta estera|Informazione separata|
|XS|Scarico valuta estera|Informazione separata|

Le operazioni informative non generano e non consumano lotti LIFO.

## **5. Logica di calcolo LIFO**

Il motore LIFO ricostruisce i lotti per ISIN sulla base della sequenza temporale delle operazioni.

L'ordinamento attualmente utilizzato è per data e ID operazione. L'ID costituisce quindi il criterio di ordinamento per operazioni aventi la stessa data.

Ogni operazione di carico genera un lotto contenente:

- ISIN.
    
- Data del lotto.
    
- ID dell'operazione.
    
- Quantità originaria.
    
- Quantità residua.
    
- Costo residuo in euro.
    

In presenza di una vendita, il motore consuma i lotti in ordine inverso rispetto alla loro costituzione.

Il costo della vendita è determinato sommando i costi attribuiti alle quantità prelevate dai singoli lotti.

La differenza tra ricavo della vendita e costo LIFO determina il risultato:

\[ PMV = Ricavo_{\text{EUR}} - Costo_{\text{LIFO}} \]

Il sistema mantiene il dettaglio dei lotti consumati per ciascuna vendita.

La ricostruzione LIFO viene eseguita anche in seguito alle modifiche delle operazioni, in modo da mantenere coerenti i risultati derivati dai dati correnti.

## **6. Precisione numerica**

Per evitare gli errori tipici dell'aritmetica binaria in virgola mobile, i calcoli utilizzano `decimal.Decimal`.

Le quantità e gli importi sono gestiti attraverso conversioni esplicite e arrotondamenti controllati.

Per ulteriori evoluzioni si raccomanda di:

- mantenere la massima precisione possibile durante i calcoli intermedi;
    
- limitare gli arrotondamenti alla fase di presentazione o registrazione finale;
    
- definire esplicitamente la precisione di quantità, prezzi, commissioni e controvalori;
    
- aggiungere test sui casi di vendita parziale e consumo di più lotti.
    

## **7. Cambio implicito e oneri**

Sono disponibili due informazioni derivate.

**Cambio implicito**

\[ Cambio = \frac{Totale\ con\ fee\ in\ valuta}{Controvalore\ EUR} \]

Il risultato rappresenta le unità di valuta originaria per un euro, secondo la convenzione impostata nell'applicazione.

**Oneri**

\[ Oneri = Totale\ con\ fee - Totale\ netto \]

Il valore consente di evidenziare la differenza tra importo comprensivo di commissioni e importo netto nella divisa dell'operazione.

## **8. Database e persistenza**

Il database è SQLite.

Il file principale è:

```
pmv_lifo.sqlite3
```

La posizione dipende dal sistema operativo:

```
Windows:
%APPDATA%\PMV_LIFO\pmv_lifo.sqlite3

Linux:
~/.local/share/pmv_lifo/pmv_lifo.sqlite3

macOS:
~/Library/Application Support/PMV_LIFO/pmv_lifo.sqlite3
```

Il database contiene le operazioni e le informazioni derivate necessarie alla ricostruzione LIFO, ai report e alla consultazione dei lotti.

Le operazioni di backup e ripristino utilizzano le funzionalità SQLite dedicate, evitando di affidarsi alla semplice copia del file mentre il database è in uso.

## **9. Importazione ed esportazione**

L'importazione supporta file delimitati da:

- Punto e virgola (`;`).
    
- Virgola (`,`).
    
- Tabulazione (`TAB`).
    

La procedura di importazione prevede una fase preliminare di verifica:

1. Lettura dell'intestazione.
    
2. Riconoscimento del separatore.
    
3. Verifica della struttura delle righe.
    
4. Controllo dei dati obbligatori.
    
5. Individuazione degli ID duplicati.
    
6. Anteprima prima dell'importazione.
    

Le righe perfettamente identiche ripetute nello stesso file possono essere considerate una sola volta. In caso di ID uguale ma contenuto differente, l'importazione deve essere bloccata per evitare ambiguità.

Per gli ID già presenti nel database è prevista la sostituzione dell'operazione esistente, mentre gli ID nuovi vengono inseriti.

Gli export sono orientati alla compatibilità con fogli elettronici e utilizzano il punto e virgola come separatore e la virgola come separatore decimale.

## **10. Reporting**

Il sistema produce report annuali comprendenti:

- Riepilogo per ISIN.
    
- Numero delle vendite.
    
- Ricavi.
    
- Costi LIFO.
    
- Plusvalenze.
    
- Minusvalenze.
    
- Saldo annuale.
    
- Dettaglio delle vendite.
    
- Lotti consumati.
    
- Interessi e dividendi.
    
- Movimenti di valuta estera.
    

Sono inoltre disponibili report relativi ai lotti ancora aperti.

I report HTML possono essere visualizzati nel browser, stampati o salvati in PDF tramite le funzionalità del browser.

## **11. Backup e ripristino**

La gestione dei backup è basata sulle API di SQLite.

Il ripristino deve prevedere:

- Verifica del file di backup.
    
- Creazione di una copia di sicurezza del database corrente.
    
- Ripristino del database selezionato.
    
- Riapertura e inizializzazione delle strutture applicative.
    

È consigliabile effettuare test periodici di ripristino, non limitandosi a verificare la sola esistenza dei file di backup.

## **12. Test e qualità**

Le aree che richiedono test automatici sono:

- Inserimento e modifica delle operazioni.
    
- Cancellazione singola e multipla.
    
- Carichi e scarichi LIFO.
    
- Vendite parziali.
    
- Vendite con consumo di più lotti.
    
- Operazioni con la stessa data.
    
- Gestione di quantità residue.
    
- Importazione CSV e TSV.
    
- Gestione dei duplicati.
    
- Ripristino del database.
    
- Generazione dei report.
    
- Calcolo di cambi e commissioni.
    

È particolarmente importante verificare la coerenza dei risultati dopo ogni modifica dello storico delle operazioni.

## **13. Limiti funzionali e fiscali**

Il motore LIFO rappresenta una ricostruzione contabile basata sulle causali e sui dati inseriti.

Non costituisce un motore fiscale completo.

In particolare, non applica automaticamente:

- Compensazione fiscale delle minusvalenze.
    
- Riporto delle minusvalenze negli esercizi successivi.
    
- Tutte le casistiche fiscali derivanti da eventi societari.
    
- Trattamenti fiscali specifici per ogni tipologia di strumento finanziario.
    

Le regole fiscali e la loro applicabilità devono essere verificate separatamente.

