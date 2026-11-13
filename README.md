# FMS_LIFO
Italian Financial Asset Lifo management
## Gestione delle operazioni finanziarie e calcolo delle plusvalenze e minusvalenze con metodo LIFO

Versione 4.0.2

Python

SQLite

Windows · Linux

**PMV LIFO** è un'applicazione desktop pensata per organizzare e consultare le operazioni relative a strumenti finanziari, ricostruire i lotti di acquisto e calcolare plusvalenze e minusvalenze attraverso il metodo LIFO.

L'obiettivo è offrire uno strumento pratico per tenere sotto controllo la propria attività finanziaria, con particolare attenzione alla ricostruzione dello storico delle operazioni e alla produzione di report.

## **A cosa serve**

Il programma consente di registrare e gestire le operazioni finanziarie effettuate nel tempo, mantenendo uno storico consultabile e aggiornabile.

Attraverso il metodo LIFO (_Last In, First Out_), il programma determina quali lotti di acquisto vengono utilizzati quando viene registrata una vendita o uno scarico.

In questo modo è possibile ricostruire il costo delle quantità vendute e determinare le relative plusvalenze o minusvalenze.

## **Funzionalità principali**

**Gestione delle operazioni**

- Inserimento, modifica e cancellazione delle operazioni.
    
- Generazione automatica dell'identificativo quando non specificato.
    
- Duplicazione delle operazioni e cancellazione multipla.
    
- Ricerca e filtri per data, titolo, ISIN e altri parametri.
    
- Visualizzazione delle principali informazioni economiche.
    

**Calcolo LIFO**

- Ricostruzione dei lotti di acquisto.
    
- Consumo dei lotti secondo il criterio Last In, First Out.
    
- Calcolo del costo dei titoli venduti.
    
- Determinazione delle plusvalenze e minusvalenze.
    
- Consultazione dei lotti ancora disponibili.
    

**Gestione delle informazioni finanziarie**

- Gestione di titoli identificati tramite codice ISIN.
    
- Gestione di operazioni in valuta estera.
    
- Calcolo del cambio implicito.
    
- Evidenziazione degli oneri e delle commissioni.
    
- Registrazione separata di interessi, dividendi e movimenti di valuta.
    

**Importazione ed esportazione**

- Importazione delle operazioni da file CSV e TSV.
    
- Anteprima dei dati prima dell'importazione.
    
- Controllo delle righe non valide e dei duplicati.
    
- Esportazione delle operazioni e dei report in formato CSV.
    

**Report e consultazione**

- Riepilogo annuale delle plusvalenze e minusvalenze.
    
- Dettaglio delle vendite e dei lotti utilizzati.
    
- Visualizzazione delle giacenze residue.
    
- Report consultabili e stampabili tramite browser, con possibilità di salvarli in PDF.
    

**Sicurezza dei dati**

- Database locale SQLite.
    
- Funzioni di backup e ripristino.
    
- Archiviazione dei dati nella cartella personale dell'utente.
    

## **Il metodo LIFO**

Il metodo LIFO considera che, in caso di vendita, vengano cedute per prime le quantità acquistate più recentemente.

Esempio:

|Operazione|Quantità|
|---|---|
|Acquisto 1|100|
|Acquisto 2|150|
|Acquisto 3|200|
|Vendita|180|

La vendita viene attribuita prima ai 200 titoli dell'ultimo acquisto, utilizzandone 180. Il programma ricostruisce il costo dei titoli venduti sulla base dei lotti effettivamente consumati.

## **Report annuali**

I report permettono di consultare:

- Ricavi delle vendite.
    
- Costi attribuiti secondo il metodo LIFO.
    
- Plusvalenze.
    
- Minusvalenze.
    
- Saldo annuale.
    
- Dettaglio delle singole vendite.
    
- Interessi e dividendi registrati.
    
- Movimenti di valuta estera.
    

## **Installazione e avvio**

Il programma è sviluppato in Python e utilizza SQLite per conservare i dati.

Sono necessari:

- Python 3.
    
- Tkinter, per l'interfaccia grafica.
    
- Nessun database server esterno.
    

Su Linux Mint e Ubuntu, se Tkinter non è già installato:

```
sudo apt install python3-tk
```

Avvio da terminale:

```
python3 pmv_lifo_crud_4_0_2.py
```

Su Windows è possibile avviare il programma eseguendo il file Python con un'installazione di Python dotata di Tkinter.

## **Dove vengono conservati i dati?**

Il database viene conservato localmente sul computer dell'utente.

- Windows: `%APPDATA%\PMV_LIFO\`
    
- Linux: `~/.local/share/pmv_lifo/`
    
- macOS: `~/Library/Application Support/PMV_LIFO/`
    

Il database principale si chiama `pmv_lifo.sqlite3`.

È consigliabile effettuare regolarmente copie di sicurezza.

## **A chi è destinato**

PMV LIFO è pensato per investitori privati e utilizzatori che desiderano mantenere uno storico organizzato delle proprie operazioni finanziarie e ottenere una ricostruzione delle plusvalenze e minusvalenze secondo il metodo LIFO.

Non richiede conoscenze di database o programmazione per l'utilizzo delle normali funzioni dell'applicazione, anche se l'installazione attuale richiede Python.

## **Avvertenze**

PMV LIFO è uno strumento di supporto alla gestione e all'analisi delle operazioni finanziarie.

I risultati dipendono dalla correttezza e completezza dei dati inseriti. Il programma non sostituisce una consulenza fiscale o finanziaria e non applica automaticamente tutte le regole fiscali, incluse le eventuali compensazioni e i riporti delle minusvalenze.

Prima di utilizzare i risultati per finalità fiscali o contabili, è necessario verificarli con un professionista qualificato.
