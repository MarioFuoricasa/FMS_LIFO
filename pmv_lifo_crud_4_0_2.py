#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gestione operazioni e plus/minusvalenze LIFO  -  versione 4.0
Autonoma: solo libreria standard (Tkinter + SQLite). Report HTML stampabili, backup e import guidato.

Avvio:     python3 pmv_lifo_crud_4.py
Database:  cartella dati utente (migrazione automatica del vecchio pmv_lifo.sqlite3)

CAUSALI (colonna «Tipo LIFO»)
  A, E = acquisto / entrata       -> crea un lotto
  C    = carico da evento societario -> crea un lotto
  V    = vendita                  -> consuma i lotti LIFO e realizza plus/minus
  S    = scarico senza realizzo   -> consuma i lotti LIFO, nessun realizzo
  --- causali SOLO INFORMATIVE: non entrano nel LIFO, non creano né consumano
      lotti, le quantità non si sommano a nulla (v5) ---
  I    = interessi attivi incassati (qualsiasi titolo)
  D    = dividendi lordi incassati
  XC   = carico di divisa estera  (ISIN = codice ISO della divisa, es. USD, CHF)
  XS   = scarico di divisa estera
  Nel report annuale compaiono in coda ai dati plus/minusvalenze, in blocchi
  separati (Interessi, Dividendi, Divise estere). Per I e D l'importo è il
  «Controvalore EUR» (lordo) e, in valuta, il «Totale netto (divisa)». Per XC/XS
  l'importo in divisa è il campo «Quantità» e il controvalore è in EUR.

COLONNE INFORMATIVE NELLA TABELLA OPERAZIONI (evidenziate con ▸)
  Cambio implicito = totale con fee in valuta originaria / controvalore in euro
                     (= unità di valuta per 1 EUR, come la quotazione EUR/USD).
                     Per invertire (EUR per 1 unità di valuta) imposta
                     CAMBIO_VALUTA_PER_EUR = False.
  Oneri            = totale con fee (valuta) - totale netto (valuta)
                     Sugli acquisti è positivo (commissioni pagate in più);
                     sulle vendite è negativo (commissioni trattenute).

NOVITÀ DELLA v4
  - Selezione multipla più semplice (trascinamento, «un clic = aggiungi/togli»,
    pulsanti Seleziona tutto / Deseleziona) e divisa precompilata dall'ISIN.
  - STORICO VENDITE CSV (scheda «Dettaglio vendite»): per anno (o tutti gli
    anni) ogni vendita è seguita dai lotti LIFO consumati, con riepilogo per
    ISIN e totali di anno (plusvalenze, minusvalenze, saldo).

NOVITÀ DELLA v3
  - ISIN = casella combinata: scegli un titolo già inserito (l'elenco mostra
    «descrizione | ISIN», e premendo la freccia dopo aver digitato qualche
    lettera l'elenco si restringe). Descrizione e DIVISA (quella dell'ultima
    operazione sull'ISIN, per data e ID) vengono compilate da sole.
    Un titolo nuovo si inserisce a mano la prima volta: poi compare in elenco.
  - Subtotali: selezionando più righe (Ctrl/Maiusc + clic, oppure Ctrl+A) in
    una qualsiasi lista compare la somma dei valori numerici. Gli importi in
    divise diverse NON vengono sommati tra loro (un totale per divisa); le
    quantità si sommano solo se le righe hanno lo stesso ISIN.

NOVITÀ DELLA v2
  - Ogni salvataggio / modifica / eliminazione / import ricalcola il LIFO
    nella STESSA transazione: se il LIFO non quadra (es. vendita senza
    acquisti) la modifica viene annullata, oppure salvata solo se lo confermi.
  - Calcoli interamente in Decimal (la v1 sommava con CAST AS REAL nel report).
  - ID automatico, duplica operazione, eliminazione multipla, filtri.
  - Report annuale con plusvalenze, minusvalenze e saldo, riepilogo per anno.
  - Dettaglio vendite con i lotti LIFO consumati da ciascuna vendita.
  - Lotti aperti (giacenza residua e costo).
  - Import CSV con numero di riga negli errori; export con colonne calcolate.

ATTENZIONE: strumento di supporto. Verifica causali, trattamento delle
commissioni, eventi societari e regole fiscali (compensazione, riporto delle
minusvalenze) con il tuo consulente: il programma NON applica compensazioni.
"""
import csv
import io
import re
import sqlite3
import sys
import unicodedata
import html
import shutil
import webbrowser
import os
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
except ImportError:          # la logica resta importabile anche senza Tk
    tk = ttk = filedialog = messagebox = None

# Archivio dati nella cartella utente, scrivibile anche dopo l'installazione.
if sys.platform == "win32": _DATA_HOME = Path(os.environ.get("APPDATA", Path.home())) / "PMV_LIFO"
elif sys.platform == "darwin": _DATA_HOME = Path.home() / "Library" / "Application Support" / "PMV_LIFO"
else: _DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "pmv_lifo"
_DATA_HOME.mkdir(parents=True, exist_ok=True)
DB_PATH = _DATA_HOME / "pmv_lifo.sqlite3"
_OLD_DB_PATH = Path(__file__).with_name("pmv_lifo.sqlite3")
if not DB_PATH.exists() and _OLD_DB_PATH.exists() and _OLD_DB_PATH.resolve() != DB_PATH.resolve(): shutil.copy2(_OLD_DB_PATH, DB_PATH)
CAMBIO_VALUTA_PER_EUR = True       # True: valuta/EUR (es. 1,08 USD per 1 EUR)

Q4 = Decimal("0.0001")
QTOL = Decimal("0.000001")         # tolleranza sulle quantità residue
CARICHI = ("A", "E", "C")            # creano lotti LIFO
SCARICHI = ("V", "S")                # consumano lotti LIFO
INTERESSI, DIVIDENDI = "I", "D"      # informative: interessi attivi / dividendi lordi incassati
DIVISA_CARICO, DIVISA_SCARICO = "XC", "XS"   # informative: carico / scarico di divisa estera
INFORMATIVE = (INTERESSI, DIVIDENDI, DIVISA_CARICO, DIVISA_SCARICO)
CAUSALI = CARICHI + SCARICHI + INFORMATIVE
LEGENDA_CAUSALI = ("A/E acquisto-entrata · C carico · V vendita · S scarico  |  "
                   "solo informative (fuori dal LIFO): I interessi attivi · D dividendi lordi · "
                   "XC carico divisa estera · XS scarico divisa estera (ISIN = codice divisa, es. USD)")
CAMPI_CSV = [
    "id_operazione", "data_operazione", "causale", "descrizione_titolo",
    "isin", "id_causale", "quantita", "divisa_titolo", "prezzo_unitario",
    "totale_divisa", "totale_con_fee", "controvalore_euro",
]
OBBLIGATORI_CSV = ["data_operazione", "isin", "id_causale", "quantita",
                   "totale_divisa", "totale_con_fee", "controvalore_euro"]


class LifoError(ValueError):
    """Il ricalcolo LIFO non è possibile (es. quantità insufficiente)."""


# --------------------------------------------------------------------------
# Utilità numeriche e di formattazione
# --------------------------------------------------------------------------
def D(value):
    """Converte in Decimal accettando 1234.56, 1234,56, 1.234,56 e 1,234.56.
    Con un solo separatore, ',' e '.' sono entrambi considerati decimali."""
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))
    s = str(value).strip().replace(" ", "").replace("\u00a0", "").replace("'", "")
    if s == "":
        return Decimal("0")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
        if s.count(".") > 1:                 # 1.234.567 -> separatori di migliaia
            s = s.replace(".", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"Numero non valido: '{value}'") from None
    if not d.is_finite():
        raise ValueError(f"Numero non valido: '{value}'")
    return d


def dstr(x):
    """Decimal -> stringa senza notazione esponenziale (per il database)."""
    return format(D(x), "f")


def fmt(value, places=2):
    """Formato italiano: 1.234,56"""
    if value is None:
        return ""
    s = f"{D(value):,.{places}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_q(value):
    """Quantità senza zeri finali inutili."""
    d = D(value).normalize()
    return fmt(d, max(0, -d.as_tuple().exponent))


def num_csv(value):
    """Numero per CSV con separatore ';' (virgola decimale, leggibile da Excel IT)."""
    return dstr(value).replace(".", ",")


def cambio_implicito(totale_con_fee, controvalore_euro):
    valuta, euro = D(totale_con_fee), D(controvalore_euro)
    if not valuta or not euro:
        return None
    return valuta / euro if CAMBIO_VALUTA_PER_EUR else euro / valuta


def oneri(totale_con_fee, totale_divisa):
    return D(totale_con_fee) - D(totale_divisa)


def fx_text(fx, divisa):
    """Cambio come testo: numero + unità di misura (evita ambiguità di verso)."""
    if fx is None:
        return "n.d."
    if (divisa or "EUR") == "EUR" and fx == 1:
        return "— (EUR)"
    unita = (divisa or "?") if CAMBIO_VALUTA_PER_EUR else "EUR"
    return f"{fmt(fx, 6)} {unita}"


FX_HEADER = "▸ CAMBIO IMPLICITO"
ONERI_HEADER = "▸ ONERI"
FX_NOTA = ("valuta per 1 EUR" if CAMBIO_VALUTA_PER_EUR else "EUR per 1 unità di valuta")


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
@contextmanager
def db():
    """Connessione con commit/rollback automatico e chiusura garantita."""
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _rinomina_vecchia_tabella(con):
    """Un database creato prima della v5 ha un CHECK che ammette solo A,E,V,S,C: SQLite non
    permette di modificarlo, quindi la tabella viene ricreata (dati copiati senza perdite)."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='operazioni'").fetchone()
    sql = (row[0] if row else "") or ""
    if not row or "CHECK" not in sql.upper() or "'XC'" in sql:
        return False
    con.execute("DROP INDEX IF EXISTS ix_operazioni_data_isin")
    con.execute("ALTER TABLE operazioni RENAME TO operazioni_old")
    return True


def init_db():
    with db() as con:
        migra = _rinomina_vecchia_tabella(con)
        con.executescript("""
        CREATE TABLE IF NOT EXISTS operazioni (
            id_operazione INTEGER PRIMARY KEY,
            data_operazione TEXT NOT NULL,
            causale TEXT,
            descrizione_titolo TEXT,
            isin TEXT NOT NULL,
            id_causale TEXT NOT NULL CHECK(id_causale IN ('A','E','V','S','C','I','D','XC','XS')),
            quantita TEXT NOT NULL,
            divisa_titolo TEXT,
            prezzo_unitario TEXT,
            totale_divisa TEXT NOT NULL,
            totale_con_fee TEXT NOT NULL,
            controvalore_euro TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_operazioni_data_isin
            ON operazioni(data_operazione, isin);
        CREATE TABLE IF NOT EXISTS lotti (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            isin TEXT NOT NULL,
            quantita_residua TEXT NOT NULL,
            costo_residuo_euro TEXT NOT NULL,
            data_lotto TEXT NOT NULL,
            id_operazione INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plus_minusvalenze (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            isin TEXT NOT NULL,
            descrizione TEXT,
            data_operazione TEXT NOT NULL,
            id_operazione INTEGER NOT NULL,
            quantita TEXT NOT NULL,
            valore_vendita_euro TEXT NOT NULL,
            costo_lifo_euro TEXT NOT NULL,
            plus_minusvalenza TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS consumi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_operazione INTEGER NOT NULL,         -- vendita/scarico
            id_operazione_lotto INTEGER NOT NULL,   -- acquisto/carico di origine
            data_lotto TEXT NOT NULL,
            quantita TEXT NOT NULL,
            costo_euro TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_consumi_op ON consumi(id_operazione);
        """)
        if migra:
            cols = ", ".join(CAMPI_CSV)
            con.execute(f"INSERT INTO operazioni ({cols}) SELECT {cols} FROM operazioni_old")
            con.execute("DROP TABLE operazioni_old")


# --------------------------------------------------------------------------
# Validazione e CRUD
# --------------------------------------------------------------------------
def parse_date(value):
    s = str(value or "").strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, f).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Data non valida: '{s}' (usa AAAA-MM-GG oppure GG/MM/AAAA).")


def validate_op(raw):
    """Normalizza e valida; restituisce un dict con valori pronti per il DB."""
    def text(k):
        return str(raw.get(k) or "").strip()

    op = {}
    idv = text("id_operazione")
    try:
        op["id_operazione"] = int(idv) if idv else None
    except ValueError:
        raise ValueError("ID non valido: deve essere un numero intero.") from None
    op["data_operazione"] = parse_date(raw.get("data_operazione"))
    op["causale"] = text("causale")
    op["descrizione_titolo"] = text("descrizione_titolo")
    op["isin"] = text("isin").upper()
    if not op["isin"]:
        raise ValueError("ISIN obbligatorio.")
    op["id_causale"] = text("id_causale").upper()
    if op["id_causale"] not in CAUSALI:
        raise ValueError("Il tipo LIFO deve essere uno tra: " + ", ".join(CAUSALI) + ".")
    informativa = op["id_causale"] in INFORMATIVE
    q = D(raw.get("quantita"))
    if q < 0 or (q == 0 and not informativa):
        raise ValueError("La quantità non può essere negativa." if informativa
                         else "La quantità deve essere maggiore di zero.")
    divisa = text("divisa_titolo").upper() or "EUR"
    if len(divisa) != 3 or not divisa.isalpha():
        raise ValueError("La divisa deve essere un codice di 3 lettere (es. EUR, USD).")
    prezzo, netto = D(raw.get("prezzo_unitario")), D(raw.get("totale_divisa"))
    fee, eur = D(raw.get("totale_con_fee")), D(raw.get("controvalore_euro"))
    if divisa == "EUR" and text("controvalore_euro") == "" and fee > 0:
        eur = fee                                  # operazione in euro: stesso importo
    if informativa and divisa == "EUR" and text("totale_divisa") == "" and fee > 0:
        netto = fee
    if min(prezzo, netto, fee, eur) < 0:
        raise ValueError("Prezzo e importi non possono essere negativi.")
    op.update(quantita=dstr(q), divisa_titolo=divisa, prezzo_unitario=dstr(prezzo),
              totale_divisa=dstr(netto), totale_con_fee=dstr(fee),
              controvalore_euro=dstr(eur))
    return op


def _next_id(con):
    return con.execute("SELECT COALESCE(MAX(id_operazione),0)+1 FROM operazioni").fetchone()[0]


def _exists(con, op_id):
    return con.execute("SELECT 1 FROM operazioni WHERE id_operazione=?", (op_id,)).fetchone() is not None


def _insert(con, op, replace=False):
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    con.execute(f"{verb} INTO operazioni ({', '.join(CAMPI_CSV)}) "
                f"VALUES ({','.join('?' * len(CAMPI_CSV))})",
                [op[k] for k in CAMPI_CSV])


def save_operation(raw, old_id=None, con=None):
    """Crea (old_id=None) o modifica (old_id=ID esistente). Restituisce l'ID."""
    if con is None:
        with db() as c:
            return save_operation(raw, old_id, c)
    op = validate_op(raw)
    if op["id_operazione"] is None:
        op["id_operazione"] = int(old_id) if old_id is not None else _next_id(con)
    new_id = op["id_operazione"]
    if old_id is None:
        if _exists(con, new_id):
            raise ValueError(f"Esiste già un'operazione con ID {new_id}.")
        _insert(con, op)
    else:
        if new_id != int(old_id) and _exists(con, new_id):
            raise ValueError(f"Esiste già un'operazione con ID {new_id}.")
        sets = ", ".join(f"{k}=?" for k in CAMPI_CSV)
        cur = con.execute(f"UPDATE operazioni SET {sets} WHERE id_operazione=?",
                          [op[k] for k in CAMPI_CSV] + [int(old_id)])
        if cur.rowcount == 0:
            raise ValueError(f"Operazione {old_id} non trovata.")
    return new_id


def delete_operations(ids, con=None):
    if con is None:
        with db() as c:
            return delete_operations(ids, c)
    for i in ids:
        con.execute("DELETE FROM operazioni WHERE id_operazione=?", (int(i),))
    return len(ids)


def apply_change(change, recalc=True):
    """Esegue change(con) e, se richiesto, il ricalcolo LIFO nella stessa
    transazione: se il LIFO solleva LifoError, NULLA viene salvato."""
    with db() as con:
        result = change(con)
        if recalc:
            recalculate_lifo(con)
    return result


# --------------------------------------------------------------------------
# Motore LIFO (in Decimal, in memoria; scrittura finale atomica)
# --------------------------------------------------------------------------
def recalculate_lifo(con=None):
    if con is None:
        with db() as c:
            return recalculate_lifo(c)
    rows = con.execute(
        "SELECT * FROM operazioni ORDER BY data_operazione, id_operazione").fetchall()
    stacks = {}                    # isin -> pila di lotti (l'ultimo è il più recente)
    pmv_rows, consumi_rows, errori = [], [], []

    for op in rows:
        q, euro = D(op["quantita"]), D(op["controvalore_euro"])
        isin, caus = op["isin"], op["id_causale"]
        if caus in INFORMATIVE:        # I, D, XC, XS: solo informazioni, fuori dal LIFO
            continue
        if caus in CARICHI:
            stacks.setdefault(isin, []).append(
                {"id": op["id_operazione"], "data": op["data_operazione"],
                 "q": q, "cost": euro})
            continue
        stack = stacks.setdefault(isin, [])
        remaining, cost_used = q, Decimal("0")
        while remaining > QTOL and stack:
            lot = stack[-1]
            take = min(remaining, lot["q"])
            if take == lot["q"]:
                cost = lot["cost"]
            else:
                cost = (lot["cost"] * take / lot["q"]).quantize(Q4, rounding=ROUND_HALF_UP)
            lot["q"] -= take
            lot["cost"] -= cost
            consumi_rows.append((op["id_operazione"], lot["id"], lot["data"],
                                 dstr(take), dstr(cost)))
            cost_used += cost
            remaining -= take
            if lot["q"] <= 0:
                stack.pop()
        if remaining > QTOL:
            errori.append(
                f"• {isin} ({op['descrizione_titolo'] or 'senza descrizione'}), operazione ID "
                f"{op['id_operazione']} del {op['data_operazione']}: mancano {fmt_q(remaining)} unità")
            q = q - remaining              # prosegue il controllo sulle altre operazioni
        if caus == "V":
            pmv = (euro - cost_used).quantize(Q4, rounding=ROUND_HALF_UP)
            pmv_rows.append((isin, op["descrizione_titolo"], op["data_operazione"],
                             op["id_operazione"], dstr(q), dstr(euro),
                             dstr(cost_used), dstr(pmv)))

    if errori:
        raise LifoError(
            "Quantità insufficiente (vendite/scarichi senza acquisti o carichi sufficienti):\n"
            + "\n".join(errori[:12]) + (f"\n… e altre {len(errori) - 12}" if len(errori) > 12 else "")
            + "\nVerifica acquisti precedenti, date e tipi LIFO.")
    con.execute("DELETE FROM lotti")
    con.execute("DELETE FROM plus_minusvalenze")
    con.execute("DELETE FROM consumi")
    con.executemany("""INSERT INTO plus_minusvalenze
        (isin,descrizione,data_operazione,id_operazione,quantita,
         valore_vendita_euro,costo_lifo_euro,plus_minusvalenza)
        VALUES (?,?,?,?,?,?,?,?)""", pmv_rows)
    con.executemany("""INSERT INTO consumi
        (id_operazione,id_operazione_lotto,data_lotto,quantita,costo_euro)
        VALUES (?,?,?,?,?)""", consumi_rows)
    for isin, stack in stacks.items():
        for lot in stack:
            if lot["q"] > 0:
                con.execute("""INSERT INTO lotti
                    (isin,quantita_residua,costo_residuo_euro,data_lotto,id_operazione)
                    VALUES (?,?,?,?,?)""",
                    (isin, dstr(lot["q"]), dstr(lot["cost"]), lot["data"], lot["id"]))
    return len(pmv_rows)


# --------------------------------------------------------------------------
# Report e interrogazioni
# --------------------------------------------------------------------------
def titoli_noti():
    """{isin: descrizione} dei titoli già inseriti (vale l'ultima descrizione non vuota)."""
    with db() as con:
        rows = con.execute("SELECT isin, descrizione_titolo FROM operazioni "
                           "ORDER BY data_operazione, id_operazione").fetchall()
    out = {}
    for r in rows:
        d = (r["descrizione_titolo"] or "").strip()
        if r["isin"] not in out or d:
            out[r["isin"]] = d or out.get(r["isin"], "")
    return out


def divise_note():
    """{isin: divisa dell'ultima operazione} (per data e ID)."""
    with db() as con:
        rows = con.execute("SELECT isin, divisa_titolo FROM operazioni "
                           "ORDER BY data_operazione, id_operazione").fetchall()
    out = {}
    for r in rows:
        d = (r["divisa_titolo"] or "").strip().upper()
        if d:
            out[r["isin"]] = d
    return out


def anni_operazioni():
    with db() as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT substr(data_operazione,1,4) FROM operazioni ORDER BY 1 DESC")]


def anni_con_vendite():
    with db() as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT substr(data_operazione,1,4) FROM plus_minusvalenze ORDER BY 1 DESC")]


def _totali(rows):
    t = {"n": 0, "vendite": Decimal(0), "costi": Decimal(0),
         "plus": Decimal(0), "minus": Decimal(0), "saldo": Decimal(0)}
    for r in rows:
        t["n"] += r["n"]
        for k in ("vendite", "costi", "plus", "minus", "saldo"):
            t[k] += r[k]
    return t


def report_year(year):
    """Totali per ISIN dell'anno + totale generale.
    Plusvalenze = somma delle vendite in utile; minusvalenze = somma di quelle in perdita."""
    with db() as con:
        rows = con.execute("""SELECT * FROM plus_minusvalenze
            WHERE substr(data_operazione,1,4)=? ORDER BY isin, data_operazione, id_operazione""",
                           (str(year),)).fetchall()
    return _riepilogo_isin(rows)


def _riepilogo_isin(rows):
    """Aggrega righe di plus_minusvalenze per ISIN -> (lista per ISIN, totali)."""
    per_isin = {}
    for r in rows:
        g = per_isin.setdefault(r["isin"], {
            "isin": r["isin"], "descrizione": r["descrizione"] or "", "n": 0,
            "vendite": Decimal(0), "costi": Decimal(0),
            "plus": Decimal(0), "minus": Decimal(0), "saldo": Decimal(0)})
        pmv = D(r["plus_minusvalenza"])
        g["n"] += 1
        g["vendite"] += D(r["valore_vendita_euro"])
        g["costi"] += D(r["costo_lifo_euro"])
        g["plus" if pmv >= 0 else "minus"] += pmv
        g["saldo"] += pmv
    result = sorted(per_isin.values(), key=lambda g: g["isin"])
    return result, _totali(result)


def report_summary():
    """Riepilogo di tutti gli anni: [{anno, n, plus, minus, saldo}], più recente prima."""
    with db() as con:
        rows = con.execute("SELECT data_operazione, plus_minusvalenza FROM plus_minusvalenze").fetchall()
    anni = {}
    for r in rows:
        a = anni.setdefault(r["data_operazione"][:4], {
            "anno": r["data_operazione"][:4], "n": 0, "plus": Decimal(0),
            "minus": Decimal(0), "saldo": Decimal(0),
            "interessi": Decimal(0), "dividendi": Decimal(0)})
        pmv = D(r["plus_minusvalenza"])
        a["n"] += 1
        a["plus" if pmv >= 0 else "minus"] += pmv
        a["saldo"] += pmv
    for anno in anni_con_info():
        a = anni.setdefault(anno, {"anno": anno, "n": 0, "plus": Decimal(0), "minus": Decimal(0),
                                   "saldo": Decimal(0), "interessi": Decimal(0),
                                   "dividendi": Decimal(0)})
        info = report_informativo(anno)
        a["interessi"] = info["interessi"]["totali"]["eur"]
        a["dividendi"] = info["dividendi"]["totali"]["eur"]
    return sorted(anni.values(), key=lambda a: a["anno"], reverse=True)


def anni_con_info():
    """Anni con almeno un movimento informativo (I, D, XC, XS)."""
    with db() as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT substr(data_operazione,1,4) FROM operazioni "
            "WHERE id_causale IN ('I','D','XC','XS') ORDER BY 1 DESC")]


def anni_report():
    """Anni per cui esiste qualcosa da riportare (vendite o movimenti informativi)."""
    return sorted(set(anni_con_vendite()) | set(anni_con_info()), reverse=True)


def report_informativo(year):
    """Blocchi informativi dell'anno, separati dal calcolo plus/minusvalenze:
      interessi / dividendi: {movimenti, righe per (ISIN, divisa), totali{n, eur}}
      divise: {movimenti, righe per divisa (carichi, scarichi, saldo), totali}"""
    with db() as con:
        rows = con.execute("""SELECT * FROM operazioni WHERE substr(data_operazione,1,4)=?
            AND id_causale IN ('I','D','XC','XS') ORDER BY data_operazione, id_operazione""",
                           (str(year),)).fetchall()
    out = {}
    for chiave, causale in (("interessi", INTERESSI), ("dividendi", DIVIDENDI)):
        movimenti, per = [], {}
        for r in rows:
            if r["id_causale"] != causale:
                continue
            div = r["divisa_titolo"] or "EUR"
            eur, valuta = D(r["controvalore_euro"]), D(r["totale_divisa"])
            if valuta == 0 and div == "EUR":
                valuta = eur
            movimenti.append({"data": r["data_operazione"], "id": r["id_operazione"],
                              "isin": r["isin"], "descrizione": r["descrizione_titolo"] or "",
                              "divisa": div, "valuta": valuta, "eur": eur})
            g = per.setdefault((r["isin"], div), {
                "isin": r["isin"], "descrizione": "", "divisa": div, "n": 0,
                "valuta": Decimal(0), "eur": Decimal(0)})
            if r["descrizione_titolo"]:
                g["descrizione"] = r["descrizione_titolo"]
            g["n"] += 1
            g["valuta"] += valuta
            g["eur"] += eur
        movimenti.sort(key=lambda m: (m["isin"], m["data"], m["id"]))
        righe = sorted(per.values(), key=lambda g: (g["isin"], g["divisa"]))
        out[chiave] = {"movimenti": movimenti, "righe": righe, "totali": {
            "n": sum(g["n"] for g in righe),
            "eur": sum((g["eur"] for g in righe), Decimal(0))}}

    movimenti, per = [], {}
    for r in rows:
        if r["id_causale"] not in (DIVISA_CARICO, DIVISA_SCARICO):
            continue
        carico = r["id_causale"] == DIVISA_CARICO
        code, q, eur = r["isin"].upper(), D(r["quantita"]), D(r["controvalore_euro"])
        movimenti.append({"data": r["data_operazione"], "id": r["id_operazione"],
                          "tipo": "CARICO" if carico else "SCARICO", "divisa": code,
                          "quantita": q, "eur": eur})
        g = per.setdefault(code, {"divisa": code, "n_c": 0, "q_c": Decimal(0), "eur_c": Decimal(0),
                                  "n_s": 0, "q_s": Decimal(0), "eur_s": Decimal(0)})
        k = "c" if carico else "s"
        g["n_" + k] += 1
        g["q_" + k] += q
        g["eur_" + k] += eur
    for g in per.values():
        g["q_saldo"] = g["q_c"] - g["q_s"]
        g["eur_saldo"] = g["eur_c"] - g["eur_s"]
    movimenti.sort(key=lambda m: (m["divisa"], m["data"], m["id"]))
    righe = sorted(per.values(), key=lambda g: g["divisa"])
    out["divise"] = {"movimenti": movimenti, "righe": righe, "totali": {
        "n_c": sum(g["n_c"] for g in righe), "eur_c": sum((g["eur_c"] for g in righe), Decimal(0)),
        "n_s": sum(g["n_s"] for g in righe), "eur_s": sum((g["eur_s"] for g in righe), Decimal(0)),
        "eur_saldo": sum((g["eur_saldo"] for g in righe), Decimal(0))}}
    return out


def sales_detail(year=None):
    with db() as con:
        if year:
            return con.execute("""SELECT * FROM plus_minusvalenze
                WHERE substr(data_operazione,1,4)=? ORDER BY data_operazione, id_operazione""",
                               (str(year),)).fetchall()
        return con.execute("""SELECT * FROM plus_minusvalenze
            ORDER BY data_operazione, id_operazione""").fetchall()


def lots_consumed(op_id):
    with db() as con:
        return con.execute("SELECT * FROM consumi WHERE id_operazione=? ORDER BY id",
                           (int(op_id),)).fetchall()


def open_lots():
    with db() as con:
        return con.execute("""SELECT l.*, COALESCE(o.descrizione_titolo,'') descrizione
            FROM lotti l LEFT JOIN operazioni o ON o.id_operazione=l.id_operazione
            ORDER BY l.isin, l.data_lotto, l.id_operazione""").fetchall()


# --------------------------------------------------------------------------
# Import / export CSV
# --------------------------------------------------------------------------
def _norm_header(h):
    """'Prezzo_Unitario_in divisa' -> 'prezzounitarioindivisa' (senza accenti/simboli)."""
    h = unicodedata.normalize("NFKD", str(h or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", h.lower())


_ALIAS_INTESTAZIONI = {_norm_header(c): c for c in CAMPI_CSV}
_ALIAS_INTESTAZIONI.update({
    "idoperazione": "id_operazione", "id": "id_operazione", "data": "data_operazione",
    "descrizione": "descrizione_titolo", "titolo": "descrizione_titolo",
    "idcausale": "id_causale", "tipo": "id_causale", "divisa": "divisa_titolo",
    "prezzounitarioindivisa": "prezzo_unitario", "prezzo": "prezzo_unitario",
    "totaleindivisa": "totale_divisa", "totalenetto": "totale_divisa",
    "totaleconfee": "totale_con_fee", "controvaloreeuro": "controvalore_euro",
})


def _canonical_header(h):
    """Nome interno della colonna (se riconosciuta), altrimenti il nome normalizzato."""
    n = _norm_header(h)
    return _ALIAS_INTESTAZIONI.get(n, n)


def _detect_csv_delimiter(path):
    """Rileva il separatore usando intestazione e coerenza delle righe.

    Preferisce ';' nei CSV italiani quando più separatori sembrano plausibili.
    Non si basa soltanto sul numero di caratteri nella prima riga.
    """
    candidates = (';', '\t', ',')
    results = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(65536)
    for priority, delim in enumerate(candidates):
        try:
            rows = list(csv.reader(io.StringIO(sample), delimiter=delim))[:40]
        except csv.Error:
            continue
        if not rows:
            continue
        header = [_canonical_header(x) for x in rows[0]]
        width = len(header)
        if width < 2:
            continue
        recognized = sum(1 for x in OBBLIGATORI_CSV if x in header)
        nonempty = [r for r in rows[1:] if any((x or '').strip() for x in r)]
        consistent = sum(1 for r in nonempty if len(r) == width)
        total = len(nonempty)
        # Intestazione corretta e righe con lo stesso numero di colonne hanno
        # priorità; a parità viene preferito il punto e virgola.
        score = (recognized == len(OBBLIGATORI_CSV), recognized,
                 consistent / total if total else 0, width, -priority)
        results.append((score, delim))
    if not results:
        return ';'
    results.sort(reverse=True)
    best_score, best_delim = results[0]
    if best_score[1] == 0:
        raise ValueError("Non riesco a riconoscere le colonne. Verifica intestazioni e separatore: punto e virgola (;), virgola (,) oppure tabulazione (TAB).")
    return best_delim


def import_csv(path, con=None):
    """Importa operazioni. Le righe identiche con lo stesso ID sono deduplicate;
    lo stesso ID associato a dati diversi blocca l'importazione."""
    if con is None:
        with db() as c:
            return import_csv(path, c)
    count = 0
    id_rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        delim = _detect_csv_delimiter(path)
        reader = csv.DictReader(f, delimiter=delim)
        reader.fieldnames = [_canonical_header(h) for h in (reader.fieldnames or [])]
        mancanti = [c for c in OBBLIGATORI_CSV if c not in reader.fieldnames]
        if mancanti:
            raise ValueError("Colonne mancanti nel CSV: " + ", ".join(mancanti) +
                             "\nColonne trovate: " + ", ".join(h for h in reader.fieldnames if h))
        for n, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue
            try:
                op = validate_op(row)
                oid = op["id_operazione"]
                if oid is not None and oid in id_rows:
                    previous_line, previous_op = id_rows[oid]
                    if op == previous_op:
                        continue
                    raise ValueError(
                        f"ID {oid} già presente alla riga {previous_line}, ma con dati diversi."
                    )
                if oid is not None:
                    id_rows[oid] = (n, op)
                if oid is None:
                    op["id_operazione"] = _next_id(con)
                _insert(con, op, replace=True)
                count += 1
            except ValueError as e:
                raise ValueError(f"Riga {n}: {e}") from None
    return count

def export_operations(path):
    extra = ["cambio_implicito", "oneri_divisa"]
    with db() as con, open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(CAMPI_CSV + extra)
        for r in con.execute("SELECT * FROM operazioni ORDER BY data_operazione, id_operazione"):
            fx = cambio_implicito(r["totale_con_fee"], r["controvalore_euro"])
            vals = []
            for k in CAMPI_CSV:
                v = r[k]
                vals.append(num_csv(v) if k in ("quantita", "prezzo_unitario", "totale_divisa",
                                                "totale_con_fee", "controvalore_euro") else v)
            vals += [num_csv(fx.quantize(Decimal("0.00000001"))) if fx is not None else "",
                     num_csv(oneri(r["totale_con_fee"], r["totale_divisa"]))]
            w.writerow(vals)


def money_csv(value):
    """Importo per CSV: virgola decimale, almeno 2 e al massimo 4 decimali, senza arrotondare
    i valori calcolati (es. 1800,00 oppure 1550,4567)."""
    d = D(value).quantize(Q4, rounding=ROUND_HALF_UP)
    if d == 0:
        d = Decimal("0.0000")
    ent, dec = format(d, "f").split(".")
    return f"{ent},{dec.rstrip('0').ljust(2, '0')}"


def qty_csv(value):
    """Quantità per CSV senza zeri finali inutili."""
    return format(D(value).normalize(), "f").replace(".", ",")


def date_it(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def consumi_per_vendita():
    """{id operazione di vendita: [righe consumi]} nell'ordine di consumo LIFO."""
    with db() as con:
        rows = con.execute("SELECT * FROM consumi ORDER BY id").fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["id_operazione"], []).append(r)
    return out


STORICO_COLONNE = ["Tipo riga", "Data", "ID operazione", "ISIN", "Descrizione", "Quantità",
                   "Ricavo EUR", "Costo LIFO EUR", "Plus/minus EUR", "Costo unitario EUR",
                   "Giorni di detenzione"]
RIEPILOGO_COLONNE = ["ISIN", "Descrizione", "N. vendite", "Ricavi EUR", "Costo LIFO EUR",
                     "Plusvalenze EUR", "Minusvalenze EUR", "Saldo EUR"]


def _riga_totali(etichetta, t):
    return [etichetta, "", t["n"], money_csv(t["vendite"]), money_csv(t["costi"]),
            money_csv(t["plus"]), money_csv(t["minus"]), money_csv(t["saldo"])]


def _scrivi_blocchi_informativi(w, anno, info=None):
    """Blocchi in coda al report annuale: interessi attivi, dividendi lordi e movimenti di
    divisa estera. Sono informativi: non influenzano LIFO né plus/minusvalenze."""
    info = info or report_informativo(anno)
    for chiave, titolo in (("interessi", "INTERESSI ATTIVI RISCOSSI"),
                           ("dividendi", "DIVIDENDI LORDI RISCOSSI")):
        blocco = info[chiave]
        w.writerow([])
        w.writerow([f"{titolo} - ANNO {anno}"])
        if not blocco["movimenti"]:
            w.writerow(["Nessun incasso nell'anno."])
            continue
        w.writerow(["Data", "ID operazione", "ISIN", "Descrizione", "Divisa",
                    "Importo in divisa", "Importo EUR"])
        for m in blocco["movimenti"]:
            w.writerow([date_it(m["data"]), m["id"], m["isin"], m["descrizione"], m["divisa"],
                        money_csv(m["valuta"]), money_csv(m["eur"])])
        w.writerow([])
        w.writerow([f"Riepilogo per titolo - {titolo.lower()}"])
        w.writerow(["ISIN", "Descrizione", "Divisa", "N. incassi", "Importo in divisa", "Importo EUR"])
        for g in blocco["righe"]:
            w.writerow([g["isin"], g["descrizione"], g["divisa"], g["n"],
                        money_csv(g["valuta"]), money_csv(g["eur"])])
        t = blocco["totali"]
        w.writerow([f"TOTALE {titolo} {anno}", "", "", t["n"], "", money_csv(t["eur"])])

    blocco = info["divise"]
    w.writerow([])
    w.writerow([f"MOVIMENTI DI DIVISA ESTERA (CARICHI E SCARICHI) - ANNO {anno}"])
    w.writerow(["Movimenti solo informativi: non influenzano plus/minusvalenze, interessi e dividendi."])
    if not blocco["movimenti"]:
        w.writerow(["Nessun movimento di divisa estera nell'anno."])
        return
    w.writerow(["Data", "ID operazione", "Tipo", "Divisa", "Quantità in divisa",
                "Controvalore EUR", "Cambio implicito"])
    for m in blocco["movimenti"]:
        fx = cambio_implicito(m["quantita"], m["eur"])
        w.writerow([date_it(m["data"]), m["id"], m["tipo"], m["divisa"], qty_csv(m["quantita"]),
                    money_csv(m["eur"]),
                    num_csv(fx.quantize(Decimal("0.000001"))) if fx is not None else ""])
    w.writerow([])
    w.writerow(["Riepilogo per divisa"])
    w.writerow(["Divisa", "N. carichi", "Carichi in divisa", "Carichi EUR", "N. scarichi",
                "Scarichi in divisa", "Scarichi EUR", "Saldo in divisa", "Saldo EUR"])
    for g in blocco["righe"]:
        w.writerow([g["divisa"], g["n_c"], qty_csv(g["q_c"]), money_csv(g["eur_c"]), g["n_s"],
                    qty_csv(g["q_s"]), money_csv(g["eur_s"]), qty_csv(g["q_saldo"]),
                    money_csv(g["eur_saldo"])])
    t = blocco["totali"]
    w.writerow([f"TOTALE DIVISE ESTERE {anno}", t["n_c"], "", money_csv(t["eur_c"]), t["n_s"], "",
                money_csv(t["eur_s"]), "", money_csv(t["eur_saldo"])])


def export_storico_vendite(path, year=None):
    """CSV con lo storico completo delle vendite: ogni vendita è seguita dai lotti LIFO
    consumati; per ogni anno riepilogo per ISIN e totale, poi (in coda) interessi, dividendi
    e movimenti di divisa estera. Con year=None tutti gli anni, più i riepiloghi per anno."""
    sales = sales_detail(year)
    consumi = consumi_per_vendita()
    per_anno = {}
    for r in sales:
        per_anno.setdefault(r["data_operazione"][:4], []).append(r)
    anni_info = set(anni_con_info())
    if year:
        anni_info &= {str(year)}
    anni = sorted(set(per_anno) | anni_info)

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([f"STORICO VENDITE E LOTTI CONSUMATI (LIFO) - "
                    f"{'ANNO ' + str(year) if year else 'TUTTI GLI ANNI'}"])
        w.writerow([f"Generato il {date.today():%d/%m/%Y}"])
        w.writerow(["Importi in EUR, fino a 4 decimali senza arrotondamenti. Criterio LIFO: "
                    "ogni vendita consuma per primi i lotti acquistati più di recente."])
        if not anni:
            w.writerow([])
            w.writerow(["Nessuna vendita nel periodo."])
            return 0
        riepilogo_anni, info_anni = [], {}
        for anno in anni:
            rows = per_anno.get(anno, [])
            w.writerow([])
            w.writerow([f"ANNO {anno}"])
            if rows:
                w.writerow(STORICO_COLONNE)
                for r in rows:
                    q, costo = D(r["quantita"]), D(r["costo_lifo_euro"])
                    w.writerow(["VENDITA", date_it(r["data_operazione"]), r["id_operazione"],
                                r["isin"], r["descrizione"] or "", qty_csv(q),
                                money_csv(r["valore_vendita_euro"]), money_csv(costo),
                                money_csv(r["plus_minusvalenza"]),
                                money_csv(costo / q) if q else "", ""])
                    for c in consumi.get(r["id_operazione"], []):
                        cq, cc = D(c["quantita"]), D(c["costo_euro"])
                        giorni = (date.fromisoformat(r["data_operazione"])
                                  - date.fromisoformat(c["data_lotto"])).days
                        w.writerow(["  └ lotto", date_it(c["data_lotto"]), c["id_operazione_lotto"],
                                    "", "", qty_csv(cq), "", money_csv(cc), "",
                                    money_csv(cc / cq) if cq else "", giorni])
                    w.writerow([])
                per_isin, tot = _riepilogo_isin(rows)
                w.writerow([f"RIEPILOGO PER ISIN - ANNO {anno}"])
                w.writerow(RIEPILOGO_COLONNE)
                for g in per_isin:
                    w.writerow([g["isin"], g["descrizione"], g["n"], money_csv(g["vendite"]),
                                money_csv(g["costi"]), money_csv(g["plus"]),
                                money_csv(g["minus"]), money_csv(g["saldo"])])
                w.writerow(_riga_totali(f"TOTALE ANNO {anno}", tot))
            else:
                tot = _totali([])
                w.writerow(["Nessuna vendita nell'anno."])
            riepilogo_anni.append((anno, tot))
            info_anni[anno] = report_informativo(anno)
            _scrivi_blocchi_informativi(w, anno, info_anni[anno])
        if len(anni) > 1:
            w.writerow([])
            w.writerow(["RIEPILOGO PER ANNO - PLUS/MINUSVALENZE"])
            w.writerow(["Anno", ""] + RIEPILOGO_COLONNE[2:])
            for anno, t in riepilogo_anni:
                w.writerow(_riga_totali(anno, t))
            w.writerow(_riga_totali("TOTALE GENERALE", _totali([t for _, t in riepilogo_anni])))
            w.writerow([])
            w.writerow(["RIEPILOGO PER ANNO - INTERESSI, DIVIDENDI E DIVISE ESTERE (EUR)"])
            w.writerow(["Anno", "Interessi lordi", "Dividendi lordi", "Carichi divisa",
                        "Scarichi divisa", "Saldo divisa"])
            tot_i = tot_d = tot_c = tot_s = Decimal(0)
            for anno in anni:
                inf = info_anni[anno]
                i_, d_ = inf["interessi"]["totali"]["eur"], inf["dividendi"]["totali"]["eur"]
                c_, s_ = inf["divise"]["totali"]["eur_c"], inf["divise"]["totali"]["eur_s"]
                tot_i, tot_d, tot_c, tot_s = tot_i + i_, tot_d + d_, tot_c + c_, tot_s + s_
                w.writerow([anno, money_csv(i_), money_csv(d_), money_csv(c_), money_csv(s_),
                            money_csv(c_ - s_)])
            w.writerow(["TOTALE GENERALE", money_csv(tot_i), money_csv(tot_d), money_csv(tot_c),
                        money_csv(tot_s), money_csv(tot_c - tot_s)])
    return len(sales)


def export_report(path, year):
    """Report annuale CSV: plus/minusvalenze per ISIN e dettaglio vendite, poi in coda
    interessi attivi, dividendi lordi e movimenti di divisa estera dello stesso anno."""
    rows, tot = report_year(year)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([f"REPORT ANNUALE {year} - PLUS/MINUSVALENZE LIFO"])
        w.writerow([f"Generato il {date.today():%d/%m/%Y}"])
        w.writerow([])
        w.writerow(RIEPILOGO_COLONNE)
        for r in rows:
            w.writerow([r["isin"], r["descrizione"], r["n"], money_csv(r["vendite"]),
                        money_csv(r["costi"]), money_csv(r["plus"]), money_csv(r["minus"]),
                        money_csv(r["saldo"])])
        w.writerow(_riga_totali(f"TOTALE ANNO {year}", tot))
        w.writerow([])
        w.writerow(["DETTAGLIO VENDITE"])
        w.writerow(["Data", "ID operazione", "ISIN", "Descrizione", "Quantità",
                    "Ricavo EUR", "Costo LIFO EUR", "Plus/minus EUR"])
        for r in sales_detail(year):
            w.writerow([date_it(r["data_operazione"]), r["id_operazione"], r["isin"],
                        r["descrizione"] or "", qty_csv(r["quantita"]),
                        money_csv(r["valore_vendita_euro"]), money_csv(r["costo_lifo_euro"]),
                        money_csv(r["plus_minusvalenza"])])
        _scrivi_blocchi_informativi(w, year)


# --------------------------------------------------------------------------
# Strumenti per utenti finali: anteprima import, backup e report stampabili
# --------------------------------------------------------------------------
def analyze_import_csv(path):
    """Controllo preliminare del CSV/TSV. Distingue duplicati identici da conflitti."""
    errors, samples, warnings = [], [], []
    count = 0
    duplicate_count = 0
    id_rows = {}
    delim = _detect_csv_delimiter(path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=delim)
        reader.fieldnames = [_canonical_header(h) for h in (reader.fieldnames or [])]
        missing = [c for c in OBBLIGATORI_CSV if c not in reader.fieldnames]
        if missing:
            raise ValueError("Colonne obbligatorie mancanti: " + ", ".join(missing) +
                             "\nColonne riconosciute: " + ", ".join(h for h in reader.fieldnames if h))
        for line_no, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue
            try:
                op = validate_op(row)
                oid = op["id_operazione"]
                if oid is not None and oid in id_rows:
                    previous_line, previous_op = id_rows[oid]
                    if op == previous_op:
                        duplicate_count += 1
                        if len(warnings) < 30:
                            warnings.append(
                                f"Riga {line_no}: ID {oid} identico alla riga {previous_line}; "
                                "la seconda occorrenza sarà ignorata."
                            )
                        continue
                    raise ValueError(
                        f"ID {oid} già presente alla riga {previous_line}, ma con dati diversi."
                    )
                if oid is not None:
                    id_rows[oid] = (line_no, op)
                count += 1
                if len(samples) < 8:
                    samples.append((line_no, op["data_operazione"], op["id_causale"], op["isin"], op["quantita"]))
            except Exception as exc:
                errors.append(f"Riga {line_no}: {exc}")
                if len(errors) >= 30:
                    errors.append("... altri errori non visualizzati")
                    break
    return {"count": count, "errors": errors, "samples": samples,
            "delimiter": delim, "duplicate_count": duplicate_count, "warnings": warnings}


def backup_database(path):
    dest = sqlite3.connect(str(path))
    try:
        with sqlite3.connect(str(DB_PATH)) as src: src.backup(dest)
    finally: dest.close()


def restore_database(path):
    test = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    try:
        ok = test.execute("PRAGMA quick_check").fetchone()[0]
        tables = {r[0] for r in test.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if ok != "ok" or "operazioni" not in tables:
            raise ValueError("Il file selezionato non sembra un archivio PMV LIFO valido.")
    finally: test.close()
    with sqlite3.connect(str(path)) as src, sqlite3.connect(str(DB_PATH)) as dst: src.backup(dst)


def _html_page(title, subtitle, headers, rows, note="", visual_html=""):
    esc = lambda x: html.escape(str(x if x is not None else ""))
    th = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
    note_html = f'<div class="note">{esc(note)}</div>' if note else ""
    return f'''<!doctype html><html lang="it"><head><meta charset="utf-8"><title>{esc(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{{font:14px Arial,sans-serif;color:#202833;margin:28px}}h1{{font-size:22px;margin:0 0 5px}}.sub{{color:#56616d;margin-bottom:18px}}
.note{{background:#f3f6f8;padding:10px;border-left:4px solid #52738d;margin:12px 0}}
table{{border-collapse:collapse;width:100%;font-size:12px}}th{{background:#e9eef3;text-align:left}}th,td{{border:1px solid #cbd3da;padding:6px 7px;vertical-align:top}}tr:nth-child(even){{background:#f8fafb}}
.actions{{margin:0 0 16px}}button{{padding:8px 14px}}footer{{margin-top:20px;color:#697580;font-size:11px}}
@media print{{body{{margin:12mm}}.actions{{display:none}}thead{{display:table-header-group}}tr{{break-inside:avoid}}}}
</style></head><body><div class="actions"><button onclick="window.print()">Stampa / Salva come PDF</button></div>
<h1>{esc(title)}</h1><div class="sub">{esc(subtitle)}</div>{note_html}{visual_html}
<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>
<footer>Documento generato da PMV LIFO · {date.today().strftime('%d/%m/%Y')}</footer></body></html>'''


def save_html(path, title, subtitle, headers, rows, note="", visual_html=""):
    Path(path).write_text(_html_page(title, subtitle, headers, rows, note, visual_html), encoding="utf-8")


def export_html_operations(path, year=None):
    with db() as con: rows = con.execute("SELECT * FROM operazioni ORDER BY data_operazione,id_operazione").fetchall()
    out=[]
    for r in rows:
        if year and r["data_operazione"][:4] != str(year): continue
        div=r["divisa_titolo"] or "EUR"
        out.append([date_it(r["data_operazione"]),r["id_operazione"],r["id_causale"],r["isin"],r["descrizione_titolo"],fmt_q(r["quantita"]),div,fmt(r["totale_divisa"]),fmt(r["totale_con_fee"]),fmt(r["controvalore_euro"]),fx_text(cambio_implicito(r["totale_con_fee"],r["controvalore_euro"]),div),fmt(oneri(r["totale_con_fee"],r["totale_divisa"]))])
    save_html(path,"Elenco operazioni",f"Periodo: {year or 'tutti gli anni'} · {len(out)} movimenti",["Data","ID","Tipo","ISIN / codice","Descrizione","Quantità","Divisa","Netto","Con oneri","Controvalore EUR","Cambio implicito","Oneri"],out,"Il cambio implicito è espresso come unità di valuta per 1 EUR. I movimenti informativi non entrano nel calcolo LIFO.")


def export_html_annual(path, year):
    per,tot=report_year(year); rows=[]
    rows.append(["SEZIONE: PLUS / MINUSVALENZE PER ISIN","","","","","","",""])
    for r in per: rows.append([r["isin"],r["descrizione"],r["n"],fmt(r["vendite"]),fmt(r["costi"]),fmt(r["plus"]),fmt(r["minus"]),fmt(r["saldo"])])
    rows.append(["TOTALE ANNO","",tot["n"],fmt(tot["vendite"]),fmt(tot["costi"]),fmt(tot["plus"]),fmt(tot["minus"]),fmt(tot["saldo"])])
    rows.append(["SEZIONE: DETTAGLIO VENDITE","","","","","","",""])
    for r in sales_detail(year): rows.append([r["isin"],f"{date_it(r['data_operazione'])} · ID {r['id_operazione']} · {r['descrizione'] or ''}",fmt_q(r["quantita"]),fmt(r["valore_vendita_euro"]),fmt(r["costo_lifo_euro"]),"","",fmt(r["plus_minusvalenza"])])
    info=report_informativo(year)
    for key,label in (("interessi","INTERESSI ATTIVI RISCOSSI"),("dividendi","DIVIDENDI LORDI RISCOSSI")):
        block=info[key]
        rows.append([f"SEZIONE: {label}","","","","","","",""])
        for m in block["movimenti"]:
            rows.append([m["isin"],f"{date_it(m['data'])} · ID {m['id']} · {m['descrizione']}",m["divisa"],fmt(m["valuta"]),fmt(m["eur"]),"","",""])
        rows.append([f"TOTALE {label}","","","","","","",fmt(block["totali"]["eur"])])
    fx=info["divise"]
    rows.append(["SEZIONE: MOVIMENTI DI DIVISA ESTERA","","","","","","",""])
    for m in fx["movimenti"]:
        rows.append([m["divisa"],f"{date_it(m['data'])} · ID {m['id']} · {m['tipo']}",qty_csv(m["quantita"]),fmt(m["eur"]),"","","",""])
    rows.append(["TOTALE CARICHI / SCARICHI DIVISA","",fmt(fx["totali"]["n_c"]),fmt(fx["totali"]["eur_c"]),fmt(fx["totali"]["n_s"]),fmt(fx["totali"]["eur_s"]),"",fmt(fx["totali"]["eur_saldo"])])
    # Grafico orizzontale sintetico del saldo per ISIN (utile anche in stampa).
    maximum=max((abs(g["saldo"]) for g in per), default=Decimal(0)) or Decimal(1)
    bars=[]
    for g in per:
        width=float(abs(g["saldo"])/maximum*100)
        color="#23834a" if g["saldo"] >= 0 else "#c33d3d"
        bars.append(f'<div style="display:grid;grid-template-columns:150px 1fr 110px;gap:8px;align-items:center;margin:5px 0"><span>{html.escape(g["isin"])}</span><span style="background:#edf0f2;height:14px;display:block"><span style="display:block;width:{width:.2f}%;height:14px;background:{color}"></span></span><b style="text-align:right">{fmt(g["saldo"])} EUR</b></div>')
    visual=("<h2 style='font-size:16px;margin-top:20px'>Saldo per ISIN</h2>"+"".join(bars)) if bars else ""
    save_html(path,f"Report annuale LIFO {year}","Riepilogo per ISIN, vendite, interessi, dividendi e movimenti di divisa · Importi in EUR salvo diversa indicazione",["ISIN / codice","Descrizione / riferimento","N. / quantità / divisa","Ricavi / importo divisa","Costo / controvalore EUR","Plusvalenze EUR","Minusvalenze EUR","Saldo / risultato EUR"],rows,"Report di supporto basato sui movimenti registrati. Non applica compensazioni o riporti fiscali; verificare il trattamento con il proprio consulente.",visual)


def export_html_sales(path, year=None):
    sales=sales_detail(year); used=consumi_per_vendita(); rows=[]
    for r in sales:
        rows.append([date_it(r["data_operazione"]),r["id_operazione"],r["isin"],r["descrizione"],fmt_q(r["quantita"]),fmt(r["valore_vendita_euro"]),fmt(r["costo_lifo_euro"]),fmt(r["plus_minusvalenza"]),"VENDITA"])
        for c in used.get(r["id_operazione"],[]):
            days=(date.fromisoformat(r["data_operazione"])-date.fromisoformat(c["data_lotto"])).days
            rows.append([date_it(c["data_lotto"]),c["id_operazione_lotto"],"↳ lotto consumato","",fmt_q(c["quantita"]),"",fmt(c["costo_euro"]),"",f"Detenzione: {days} gg"])
    save_html(path,"Dettaglio vendite e lotti LIFO",f"Periodo: {year or 'tutti gli anni'} · {len(sales)} vendite",["Data","ID op.","ISIN / dettaglio","Descrizione","Quantità","Ricavo EUR","Costo EUR","Plus/minus EUR","Tipo riga"],rows,"Per ogni vendita sono indicati i lotti consumati secondo il criterio LIFO.")


def export_html_lots(path):
    rows=[]; total=Decimal(0)
    for r in open_lots():
        q,c=D(r["quantita_residua"]),D(r["costo_residuo_euro"]); total+=c
        rows.append([r["isin"],r["descrizione"],r["id_operazione"],date_it(r["data_lotto"]),fmt_q(q),fmt(c),fmt(c/q,4) if q else ""])
    rows.append(["TOTALE GIACENZE","","","","",fmt(total),""])
    save_html(path,"Lotti aperti e giacenze residue",f"{len(rows)-1} lotti · Costo residuo {fmt(total)} EUR",["ISIN","Descrizione","ID operazione","Data lotto","Quantità residua","Costo residuo EUR","Costo unitario EUR"],rows,"Situazione dopo l'ultimo ricalcolo LIFO riuscito.")


# --------------------------------------------------------------------------
# Interfaccia grafica
# --------------------------------------------------------------------------
def make_tree(parent, spec, height=10, selectmode="browse"):
    """spec = [(chiave, intestazione, larghezza, allineamento), ...]"""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[s[0] for s in spec], show="headings",
                        height=height, selectmode=selectmode)
    for key, head, width, anchor in spec:
        tree.heading(key, text=head)
        tree.column(key, width=width, minwidth=40, anchor=anchor)
    sy = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    sx = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
    tree.grid(row=0, column=0, sticky="nsew")
    sy.grid(row=0, column=1, sticky="ns")
    sx.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)

    def select_all(_e=None):
        tree.selection_set(tree.get_children())
        return "break"
    tree.bind("<Command-a>" if sys.platform == "darwin" else "<Control-a>", select_all)

    # Selezione con il mouse indipendente dalla piattaforma:
    #  - trascinando con il tasto premuto si seleziona l'intervallo di righe
    #  - con «Selezione multipla con un clic» attiva, ogni clic aggiunge/toglie una riga
    drag = {"anchor": None}

    def press(e):
        drag["anchor"] = None
        iid = tree.identify_row(e.y)
        if tree.identify_region(e.x, e.y) != "cell" or not iid:
            return
        multi = SELEZIONE.get("multi")
        if multi is not None and multi.get():
            tree.selection_toggle(iid)
            tree.focus(iid)
            return "break"
        if not e.state & 0x000D:            # nessun Maiusc/Ctrl/Cmd/Alt: avvia trascinamento
            drag["anchor"] = iid

    def motion(e):
        anchor = drag["anchor"]
        if not anchor:
            return
        h = tree.winfo_height()
        if e.y > h - 25:
            tree.yview_scroll(1, "units")
        elif e.y < 25:
            tree.yview_scroll(-1, "units")
        iid = tree.identify_row(min(max(e.y, 25), h - 25))
        if not iid:
            return
        kids = tree.get_children()
        a, b = sorted((kids.index(anchor), kids.index(iid)))
        tree.selection_set(kids[a:b + 1])

    tree.bind("<ButtonPress-1>", press)
    tree.bind("<B1-Motion>", motion, add="+")
    tree.bind("<ButtonRelease-1>", lambda _e: drag.update(anchor=None), add="+")
    return frame, tree


SELEZIONE = {"multi": None}      # BooleanVar «selezione multipla con un clic» (impostata da App)


def clear_tree(tree):
    tree.delete(*tree.get_children())


class SubtotalBar:
    """Etichetta con i subtotali delle righe selezionate di un Treeview.
    columns = [(chiave, etichetta, modo, decimali)], con modo:
      'sum'  somma semplice
      'qty'  somma di quantità (senza zeri finali inutili)
      'isin' somma delle quantità, solo se tutte le righe hanno lo stesso ISIN
      'div'  somma separata per divisa (importi in valute diverse non si sommano)
    I valori numerici grezzi si registrano con add(iid, **valori) (Decimal)."""
    HINT = ("Subtotali: seleziona più righe per vedere la somma dei valori numerici "
            "(trascina il mouse, Maiusc+clic per un intervallo, Ctrl/Cmd+clic per aggiungere; "
            "oppure usa «Selezione multipla» e «Seleziona tutto» in basso).")

    def __init__(self, parent, tree, columns, extra=None):
        self.tree, self.columns, self.extra = tree, columns, extra
        self.data = {}
        self.var = tk.StringVar(value=self.HINT)
        self.label = ttk.Label(parent, textvariable=self.var, anchor="w", justify="left",
                               background="#eaf3fb", foreground="#245b83", padding=(8, 5))
        parent.bind("<Configure>",
                    lambda e: self.label.configure(wraplength=max(300, e.width - 40)), add="+")
        tree.bind("<<TreeviewSelect>>", self.update, add="+")

    def reset(self):
        self.data.clear()
        self.var.set(self.HINT)

    def add(self, iid, **values):
        self.data[str(iid)] = values

    def update(self, _e=None):
        items = [self.data[i] for i in self.tree.selection() if i in self.data]
        if len(items) < 2:
            self.var.set(self.HINT)
            return
        parts = [f"{len(items)} righe selezionate"]
        for key, label, mode, places in self.columns:
            if mode == "div":
                tot = {}
                for it in items:
                    tot[it["divisa"]] = tot.get(it["divisa"], Decimal(0)) + it[key]
                txt = "; ".join(f"{fmt(v, places)} {d}" for d, v in sorted(tot.items()))
            elif mode == "qty":
                txt = fmt_q(sum((it[key] for it in items), Decimal(0)))
            elif mode == "isin":
                if len({it["isin"] for it in items}) == 1:
                    txt = fmt_q(sum((it[key] for it in items), Decimal(0)))
                else:
                    txt = "n.a. (ISIN diversi)"
            else:
                txt = fmt(sum((it[key] for it in items), Decimal(0)), places)
            parts.append(f"{label}: {txt}")
        if self.extra:
            e = self.extra(items)
            if e:
                parts.append(e)
        self.var.set("   |   ".join(parts))


def fx_medio_ponderato(items):
    """Cambio medio ponderato, solo se le righe sono tutte nella stessa divisa estera."""
    divise = {it["divisa"] for it in items}
    if len(divise) != 1:
        return ""
    div = divise.pop()
    if div == "EUR":
        return ""
    fx = cambio_implicito(sum((it["fee"] for it in items), Decimal(0)),
                          sum((it["eur"] for it in items), Decimal(0)))
    return f"Cambio medio ponderato: {fx_text(fx, div)}"


class App:
    COLOR_OK, COLOR_KO, COLOR_INFO = "#1a7f37", "#b42318", "#245b83"

    def __init__(self, root):
        self.root = root
        root.title("PMV LIFO – Gestione investimenti e plus/minusvalenze")
        root.geometry("1500x820")
        root.minsize(1150, 650)
        self.selected_id = None
        self.lifo_ok = True
        self.multi_click = tk.BooleanVar(value=False)
        SELEZIONE["multi"] = self.multi_click
        self.titoli, self.divise = {}, {}
        self._isin_applied = None      # ISIN per cui descrizione/divisa sono già state proposte
        self.vars = {k: tk.StringVar() for k in CAMPI_CSV}
        self.filter_text = tk.StringVar()
        self.filter_year = tk.StringVar(value="Tutti")
        self.year = tk.StringVar(value=str(date.today().year))
        self.detail_year = tk.StringVar(value="Tutti")
        self.status = tk.StringVar()
        self.build()
        self.clear_form()
        self.recalc(silent=True)
        self.refresh_all()

    # ---- costruzione ------------------------------------------------------
    def build(self):
        bottom = ttk.Frame(self.root)
        bottom.pack(side="bottom", fill="x")
        self.status_lbl = ttk.Label(bottom, textvariable=self.status, padding=(10, 3))
        self.status_lbl.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="Deseleziona", command=self.select_none).pack(side="right", padx=(2, 8), pady=2)
        ttk.Button(bottom, text="Seleziona tutto", command=self.select_all_current).pack(side="right", pady=2)
        ttk.Checkbutton(bottom, text="Selezione multipla con un clic",
                        variable=self.multi_click).pack(side="right", padx=10)
        self.nb = nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.tab_ops, self.tab_rep = ttk.Frame(nb), ttk.Frame(nb)
        self.tab_det, self.tab_lots = ttk.Frame(nb), ttk.Frame(nb)
        nb.add(self.tab_ops, text="  Operazioni  ")
        nb.add(self.tab_rep, text="  Report annuale  ")
        nb.add(self.tab_det, text="  Dettaglio vendite  ")
        nb.add(self.tab_lots, text="  Lotti aperti  ")
        self.build_ops()
        self.build_report()
        self.build_detail()
        self.build_lots()

    def build_ops(self):
        p = self.tab_ops
        top = ttk.Frame(p, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Operazioni", font=("TkDefaultFont", 14, "bold")).pack(side="left")
        ttk.Button(top, text="Backup dati", command=self.backup_file).pack(side="right", padx=3)
        ttk.Button(top, text="Ripristina backup", command=self.restore_file).pack(side="right", padx=3)
        ttk.Button(top, text="Stampa elenco", command=self.print_operations).pack(side="right", padx=3)
        ttk.Button(top, text="Importa CSV", command=self.import_file).pack(side="right", padx=3)
        ttk.Button(top, text="Esporta operazioni", command=self.export_file).pack(side="right", padx=3)
        ttk.Button(top, text="Ricalcola LIFO", command=self.recalc).pack(side="right", padx=3)

        form = ttk.LabelFrame(p, text="Inserimento / modifica operazione", padding=8)
        form.pack(fill="x", padx=6, pady=4)
        fields = [
            ("ID (vuoto = automatico)", "id_operazione"), ("Data (AAAA-MM-GG)", "data_operazione"),
            ("Causale descrittiva", "causale"), ("Descrizione titolo", "descrizione_titolo"),
            ("ISIN (scegli o digita)", "isin"), ("Tipo / causale LIFO", "id_causale"),
            ("Quantità", "quantita"), ("Divisa (es. USD)", "divisa_titolo"),
            ("Prezzo unitario", "prezzo_unitario"), ("Totale netto (divisa)", "totale_divisa"),
            ("Totale con fee (divisa)", "totale_con_fee"), ("Controvalore EUR", "controvalore_euro"),
        ]
        for i, (label, key) in enumerate(fields):
            r, c = divmod(i, 6)
            cell = ttk.Frame(form)
            cell.grid(row=r, column=c, sticky="ew", padx=4, pady=3)
            ttk.Label(cell, text=label).pack(anchor="w")
            if key == "isin":
                self.isin_cb = ttk.Combobox(cell, textvariable=self.vars[key], width=40,
                                            postcommand=self.fill_isin_values)
                self.isin_cb.pack(fill="x")
                self.isin_cb.bind("<<ComboboxSelected>>", self.on_isin_selected)
                self.isin_cb.bind("<FocusOut>", self.on_isin_leave)
                self.isin_cb.bind("<Return>", self.on_isin_leave)
            elif key == "id_causale":
                ttk.Combobox(cell, textvariable=self.vars[key], values=CAUSALI,
                             width=15, state="readonly").pack(fill="x")
            else:
                ttk.Entry(cell, textvariable=self.vars[key], width=19).pack(fill="x")
            form.columnconfigure(c, weight=1)
        bar = ttk.Frame(form)
        bar.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(6, 0))
        ttk.Label(form, text=LEGENDA_CAUSALI, foreground="#555555",
                  font=("TkDefaultFont", 9)).grid(row=3, column=0, columnspan=6, sticky="w", pady=(5, 0))
        ttk.Button(bar, text="Nuova / Pulisci", command=self.clear_form).pack(side="left", padx=3)
        ttk.Button(bar, text="Salva", command=self.save).pack(side="left", padx=3)
        ttk.Button(bar, text="Duplica selezionata", command=self.duplicate).pack(side="left", padx=3)
        ttk.Button(bar, text="Elimina selezionate", command=self.delete).pack(side="left", padx=3)
        self.preview = tk.StringVar()
        ttk.Label(bar, textvariable=self.preview, foreground=self.COLOR_INFO,
                  font=("TkDefaultFont", 10, "bold")).pack(side="right", padx=8)
        for k in ("totale_divisa", "totale_con_fee", "controvalore_euro", "divisa_titolo"):
            self.vars[k].trace_add("write", self.update_preview)

        flt = ttk.Frame(p, padding=(8, 4))
        flt.pack(fill="x")
        ttk.Label(flt, text="Filtro ISIN/descrizione:").pack(side="left")
        e = ttk.Entry(flt, textvariable=self.filter_text, width=24)
        e.pack(side="left", padx=4)
        ttk.Label(flt, text="Anno:").pack(side="left", padx=(10, 0))
        self.ops_year_cb = ttk.Combobox(flt, textvariable=self.filter_year, width=8, state="readonly")
        self.ops_year_cb.pack(side="left", padx=4)
        self.count_lbl = ttk.Label(flt, text="")
        self.count_lbl.pack(side="left", padx=12)
        ttk.Label(flt, foreground=self.COLOR_INFO,
                  text=f"▸ Cambio implicito = totale con fee ÷ controvalore EUR ({FX_NOTA})   |   "
                       "▸ Oneri = totale con fee − totale netto").pack(side="right")
        self.filter_text.trace_add("write", lambda *_: self.refresh_ops())
        self.ops_year_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_ops())

        spec = [("id", "ID", 85, "e"), ("data", "Data", 85, "w"), ("isin", "ISIN", 115, "w"),
                ("descr", "Descrizione", 170, "w"), ("tipo", "Tipo", 45, "center"),
                ("q", "Quantità", 90, "e"), ("divisa", "Divisa", 55, "center"),
                ("netto", "Netto (divisa)", 120, "e"),
                ("fee", "Con fee (divisa)", 125, "e"),
                ("eur", "Controvalore EUR", 130, "e"),
                ("fx", FX_HEADER, 190, "e"), ("oneri", ONERI_HEADER, 130, "e")]
        frame, self.tree = make_tree(p, spec, selectmode="extended")
        self.sub_ops = SubtotalBar(p, self.tree, [
            ("q", "Quantità", "isin", 6), ("netto", "Netto", "div", 2),
            ("fee", "Con fee", "div", 2), ("eur", "Controvalore EUR", "sum", 2),
            ("oneri", "Oneri", "div", 2)], extra=fx_medio_ponderato)
        self.sub_ops.label.pack(side="bottom", fill="x", padx=6, pady=(0, 4))
        frame.pack(fill="both", expand=True, padx=6, pady=5)
        self.tree.bind("<<TreeviewSelect>>", self.on_select, add="+")

    def build_report(self):
        p = self.tab_rep
        top = ttk.Frame(p, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Anno:").pack(side="left")
        self.rep_cb = ttk.Combobox(top, textvariable=self.year, width=8)
        self.rep_cb.pack(side="left", padx=4)
        self.rep_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_report())
        self.rep_cb.bind("<Return>", lambda _e: self.refresh_report())
        ttk.Button(top, text="Aggiorna", command=self.refresh_report).pack(side="left", padx=4)
        ttk.Button(top, text="Esporta report CSV", command=self.export_report_csv).pack(side="left", padx=4)
        ttk.Button(top, text="Stampa / PDF", command=self.print_annual).pack(side="left", padx=4)
        self.warn_lbl = ttk.Label(top, text="", foreground=self.COLOR_KO)
        self.warn_lbl.pack(side="left", padx=12)

        # riepilogo di tutti gli anni: sempre visibile in basso
        low = ttk.Frame(p)
        low.pack(side="bottom", fill="x")
        ttk.Label(low, text="Riepilogo per anno (doppio clic su una riga per aprire l'anno)",
                  padding=(10, 4)).pack(anchor="w")
        spec2 = [("anno", "Anno", 70, "w"), ("n", "N. vendite", 80, "e"),
                 ("plus", "Plusvalenze EUR", 125, "e"), ("minus", "Minusvalenze EUR", 130, "e"),
                 ("saldo", "Saldo EUR", 120, "e"), ("int", "Interessi lordi EUR", 135, "e"),
                 ("div", "Dividendi lordi EUR", 140, "e")]
        frame2, self.sum_tree = make_tree(low, spec2, height=4, selectmode="extended")
        frame2.pack(fill="x", padx=8)
        self.sub_sum = SubtotalBar(low, self.sum_tree, [
            ("n", "N. vendite", "sum", 0), ("plus", "Plusvalenze", "sum", 2),
            ("minus", "Minusvalenze", "sum", 2), ("saldo", "Saldo", "sum", 2),
            ("interessi", "Interessi", "sum", 2), ("dividendi", "Dividendi", "sum", 2)])
        self.sub_sum.label.pack(fill="x", padx=8, pady=(0, 6))
        self.sum_tree.bind("<Double-1>", self.open_year_from_summary)

        # blocchi dell'anno: plus/minusvalenze, poi (in coda) interessi/dividendi e divise
        self.rep_nb = ttk.Notebook(p)
        self.rep_nb.pack(fill="both", expand=True, padx=8, pady=(4, 0))
        t_pmv, t_inc, t_fx = (ttk.Frame(self.rep_nb, padding=4) for _ in range(3))
        self.rep_nb.add(t_pmv, text="  Plus/minusvalenze  ")
        self.rep_nb.add(t_inc, text="  Interessi e dividendi  ")
        self.rep_nb.add(t_fx, text="  Divise estere (XC / XS)  ")

        spec = [("isin", "ISIN", 120, "w"), ("descr", "Descrizione", 240, "w"),
                ("n", "N. vendite", 80, "e"), ("ricavi", "Ricavi EUR", 120, "e"),
                ("costi", "Costo LIFO EUR", 125, "e"), ("plus", "Plusvalenze EUR", 125, "e"),
                ("minus", "Minusvalenze EUR", 130, "e"), ("saldo", "Saldo EUR", 125, "e")]
        frame, self.rep_tree = make_tree(t_pmv, spec, height=8, selectmode="extended")
        frame.pack(fill="both", expand=True)
        self.sub_rep = SubtotalBar(t_pmv, self.rep_tree, [
            ("n", "N. vendite", "sum", 0), ("ricavi", "Ricavi", "sum", 2),
            ("costi", "Costo LIFO", "sum", 2), ("plus", "Plusvalenze", "sum", 2),
            ("minus", "Minusvalenze", "sum", 2), ("saldo", "Saldo", "sum", 2)])
        self.sub_rep.label.pack(fill="x", pady=(0, 4))
        tot = ttk.LabelFrame(t_pmv, text="Totale anno", padding=8)
        tot.pack(fill="x", pady=2)
        self.tot_vars = {k: tk.StringVar(value="—") for k in ("plus", "minus", "saldo")}
        self.tot_lbls = {}
        for i, (k, label) in enumerate([("plus", "Plusvalenze"), ("minus", "Minusvalenze"),
                                        ("saldo", "Risultato netto")]):
            cell = ttk.Frame(tot)
            cell.grid(row=0, column=i, padx=25)
            ttk.Label(cell, text=label).pack()
            lbl = ttk.Label(cell, textvariable=self.tot_vars[k], font=("TkDefaultFont", 14, "bold"))
            lbl.pack()
            self.tot_lbls[k] = lbl

        self.int_tree, self.sub_int, self.int_tot = self._income_block(
            t_inc, "Interessi attivi riscossi (causale I) - fuori dal LIFO")
        self.div_tree, self.sub_div, self.div_tot = self._income_block(
            t_inc, "Dividendi lordi riscossi (causale D) - fuori dal LIFO")

        ttk.Label(t_fx, foreground=self.COLOR_INFO, padding=(2, 0, 2, 4),
                  text="Movimenti solo informativi: non influenzano plus/minusvalenze, interessi e "
                       "dividendi. L'ISIN è il codice della divisa; «in divisa» = campo Quantità.").pack(anchor="w")
        specx = [("divisa", "Divisa", 70, "center"), ("n_c", "N. carichi", 80, "e"),
                 ("q_c", "Carichi in divisa", 130, "e"), ("eur_c", "Carichi EUR", 120, "e"),
                 ("n_s", "N. scarichi", 85, "e"), ("q_s", "Scarichi in divisa", 130, "e"),
                 ("eur_s", "Scarichi EUR", 120, "e"), ("q_saldo", "Saldo in divisa", 130, "e"),
                 ("eur_saldo", "Saldo EUR", 120, "e")]
        framex, self.fx_tree = make_tree(t_fx, specx, height=8, selectmode="extended")
        framex.pack(fill="both", expand=True)
        self.sub_fx = SubtotalBar(t_fx, self.fx_tree, [
            ("n_c", "N. carichi", "sum", 0), ("q_c", "Carichi in divisa", "div", 2),
            ("eur_c", "Carichi EUR", "sum", 2), ("n_s", "N. scarichi", "sum", 0),
            ("q_s", "Scarichi in divisa", "div", 2), ("eur_s", "Scarichi EUR", "sum", 2),
            ("q_saldo", "Saldo in divisa", "div", 2), ("eur_saldo", "Saldo EUR", "sum", 2)])
        self.sub_fx.label.pack(fill="x", pady=(0, 4))
        totx = ttk.LabelFrame(t_fx, text="Totale blocco divise estere (EUR)", padding=8)
        totx.pack(fill="x", pady=2)
        self.fx_tot = {k: tk.StringVar(value="—") for k in ("car", "sca", "saldo")}
        for i, (k, label) in enumerate([("car", "Totale carichi"), ("sca", "Totale scarichi"),
                                        ("saldo", "Saldo carichi − scarichi")]):
            cell = ttk.Frame(totx)
            cell.grid(row=0, column=i, padx=25)
            ttk.Label(cell, text=label).pack()
            ttk.Label(cell, textvariable=self.fx_tot[k], font=("TkDefaultFont", 14, "bold")).pack()

    def _income_block(self, parent, title):
        """Tabella per titolo + subtotali + totale, per interessi o dividendi."""
        box = ttk.LabelFrame(parent, text=title, padding=4)
        box.pack(fill="both", expand=True, pady=3)
        spec = [("isin", "ISIN", 120, "w"), ("descr", "Descrizione", 260, "w"),
                ("divisa", "Divisa", 70, "center"), ("n", "N. incassi", 90, "e"),
                ("valuta", "Importo in divisa", 140, "e"), ("eur", "Importo EUR", 140, "e")]
        frame, tree = make_tree(box, spec, height=4, selectmode="extended")
        frame.pack(fill="both", expand=True)
        bar = SubtotalBar(box, tree, [("n", "N. incassi", "sum", 0),
                                      ("valuta", "Importo in divisa", "div", 2),
                                      ("eur", "Importo EUR", "sum", 2)])
        bar.label.pack(fill="x", pady=(2, 0))
        total = tk.StringVar(value="—")
        ttk.Label(box, textvariable=total, font=("TkDefaultFont", 11, "bold")).pack(anchor="w", pady=(4, 0))
        return tree, bar, total

    def build_detail(self):
        p = self.tab_det
        top = ttk.Frame(p, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Anno:").pack(side="left")
        self.det_cb = ttk.Combobox(top, textvariable=self.detail_year, width=8, state="readonly")
        self.det_cb.pack(side="left", padx=4)
        self.det_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_detail())
        ttk.Button(top, text="Esporta storico vendite CSV",
                   command=self.export_storico).pack(side="left", padx=8)
        ttk.Button(top, text="Stampa / PDF", command=self.print_sales).pack(side="left", padx=4)
        ttk.Label(top, text="Seleziona una vendita per vedere i lotti LIFO consumati. "
                            "L'esportazione usa l'anno scelto («Tutti» = tutti gli anni in un file).",
                  foreground=self.COLOR_INFO).pack(side="left", padx=4)
        spec = [("data", "Data", 90, "w"), ("id", "ID op.", 60, "e"), ("isin", "ISIN", 120, "w"),
                ("descr", "Descrizione", 220, "w"), ("q", "Quantità", 90, "e"),
                ("ricavo", "Ricavo EUR", 120, "e"), ("costo", "Costo LIFO EUR", 125, "e"),
                ("pmv", "Plus/minus EUR", 125, "e")]
        frame, self.det_tree = make_tree(p, spec, height=12, selectmode="extended")
        frame.pack(fill="both", expand=True, padx=8, pady=(4, 0))
        self.sub_det = SubtotalBar(p, self.det_tree, [
            ("q", "Quantità", "isin", 6), ("ricavo", "Ricavo EUR", "sum", 2),
            ("costo", "Costo LIFO EUR", "sum", 2), ("pmv", "Plus/minus EUR", "sum", 2)])
        self.sub_det.label.pack(fill="x", padx=8, pady=(0, 4))
        self.det_tree.bind("<<TreeviewSelect>>", self.on_detail_select, add="+")
        ttk.Label(p, text="Lotti consumati dalla vendita selezionata", padding=(10, 4)).pack(anchor="w")
        spec2 = [("lotto", "ID op. acquisto", 110, "e"), ("data", "Data acquisto", 110, "w"),
                 ("q", "Quantità consumata", 140, "e"), ("costo", "Costo EUR", 130, "e")]
        frame2, self.con_tree = make_tree(p, spec2, height=6, selectmode="extended")
        frame2.pack(fill="x", padx=8, pady=(0, 0))
        self.sub_con = SubtotalBar(p, self.con_tree, [
            ("q", "Quantità", "qty", 6), ("costo", "Costo EUR", "sum", 2)])
        self.sub_con.label.pack(fill="x", padx=8, pady=(0, 8))

    def build_lots(self):
        p = self.tab_lots
        tools = ttk.Frame(p, padding=6); tools.pack(fill="x")
        ttk.Button(tools, text="Stampa / PDF", command=self.print_lots).pack(side="left", padx=3)
        ttk.Button(tools, text="Esporta CSV", command=self.export_lots_csv).pack(side="left", padx=3)
        self.lots_lbl = ttk.Label(p, text="", padding=8, font=("TkDefaultFont", 10, "bold"))
        self.lots_lbl.pack(anchor="w")
        spec = [("isin", "ISIN", 120, "w"), ("descr", "Descrizione", 240, "w"),
                ("lotto", "ID op. lotto", 100, "e"), ("data", "Data lotto", 100, "w"),
                ("q", "Quantità residua", 130, "e"), ("costo", "Costo residuo EUR", 140, "e"),
                ("unit", "Costo medio unit. EUR", 150, "e")]
        frame, self.lots_tree = make_tree(p, spec, height=18, selectmode="extended")
        self.sub_lots = SubtotalBar(p, self.lots_tree, [
            ("q", "Quantità residua", "isin", 6), ("costo", "Costo residuo EUR", "sum", 2)])
        self.sub_lots.label.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        frame.pack(fill="both", expand=True, padx=8, pady=4)

    # ---- stato -----------------------------------------------------------
    def set_status(self, ok, msg):
        self.lifo_ok = ok
        self.status.set(("✔ " if ok else "✖ LIFO NON ALLINEATO: ") + msg)
        self.status_lbl.configure(foreground=self.COLOR_OK if ok else self.COLOR_KO)
        self.warn_lbl.configure(text="" if ok else "Attenzione: il LIFO non è allineato, "
                                                    "il report potrebbe essere obsoleto.")

    def update_preview(self, *_):
        try:
            fx = cambio_implicito(self.vars["totale_con_fee"].get(), self.vars["controvalore_euro"].get())
            on = oneri(self.vars["totale_con_fee"].get(), self.vars["totale_divisa"].get())
            div = self.vars["divisa_titolo"].get().strip().upper() or "EUR"
            self.preview.set(f"Cambio implicito: {fx_text(fx, div)}   |   Oneri: {fmt(on)} {div}")
        except ValueError:
            self.preview.set("Cambio implicito / Oneri: dati non numerici")

    # ---- aggiornamento viste --------------------------------------------
    def refresh_all(self):
        ops_years = anni_operazioni()
        sale_years = anni_con_vendite()
        self.ops_year_cb["values"] = ["Tutti"] + ops_years
        if self.filter_year.get() not in ["Tutti"] + ops_years:
            self.filter_year.set("Tutti")
        self.det_cb["values"] = ["Tutti"] + sale_years
        if self.detail_year.get() not in ["Tutti"] + sale_years:
            self.detail_year.set("Tutti")
        report_years = anni_report()          # anni con vendite o movimenti informativi
        self.rep_cb["values"] = report_years
        if self.year.get() not in report_years and report_years:
            self.year.set(report_years[0])
        self.refresh_titoli()
        self.refresh_ops()
        self.refresh_report()
        self.refresh_detail()
        self.refresh_lots()

    def current_tree(self):
        """Lista principale della scheda attiva."""
        return [self.tree, self.rep_tree, self.det_tree, self.lots_tree][self.nb.index(self.nb.select())]

    def select_all_current(self):
        t = self.current_tree()
        t.selection_set(t.get_children())

    def select_none(self):
        t = self.current_tree()
        t.selection_remove(t.selection())

    def refresh_titoli(self):
        """Aggiorna l'elenco dei titoli già inseriti per la casella ISIN."""
        self.titoli = titoli_noti()
        self.divise = divise_note()
        self.fill_isin_values()

    @staticmethod
    def _isin_label(isin, descr):
        return f"{descr}  |  {isin}" if descr else isin

    def fill_isin_values(self):
        """Valori della tendina. Se nella casella c'è un testo parziale l'elenco si
        restringe ai titoli che lo contengono (in ISIN o descrizione)."""
        txt = self.vars["isin"].get().strip().lower()
        if txt in {i.lower() for i in self.titoli}:
            txt = ""
        voci = sorted(self.titoli.items(), key=lambda t: (t[1].lower() or "~", t[0]))
        self.isin_cb["values"] = [self._isin_label(i, d) for i, d in voci
                                  if not txt or txt in i.lower() or txt in d.lower()]

    def on_isin_selected(self, _e=None):
        """Titolo scelto dall'elenco: scrive l'ISIN e compila descrizione e divisa."""
        isin = self.vars["isin"].get().rsplit("|", 1)[-1].strip().upper()
        self.vars["isin"].set(isin)
        if isin in self.titoli:
            self.vars["descrizione_titolo"].set(self.titoli[isin])
            if isin in self.divise:
                self.vars["divisa_titolo"].set(self.divise[isin])
        self._isin_applied = isin
        self.fill_isin_values()

    def on_isin_leave(self, _e=None):
        """ISIN digitato a mano e già noto: propone descrizione (se vuota) e divisa
        (solo per una nuova operazione). Avviene una volta per ISIN: se poi cambi
        la divisa a mano, uscendo di nuovo dal campo non viene sovrascritta."""
        isin = self.vars["isin"].get().rsplit("|", 1)[-1].strip().upper()
        if isin != self.vars["isin"].get():
            self.vars["isin"].set(isin)
        if isin not in self.titoli or isin == self._isin_applied:
            return
        self._isin_applied = isin
        if not self.vars["descrizione_titolo"].get().strip():
            self.vars["descrizione_titolo"].set(self.titoli[isin])
        if self.selected_id is None and isin in self.divise:
            self.vars["divisa_titolo"].set(self.divise[isin])

    def refresh_ops(self):
        clear_tree(self.tree)
        self.sub_ops.reset()
        with db() as con:
            rows = con.execute("SELECT * FROM operazioni ORDER BY data_operazione, id_operazione").fetchall()
        needle = self.filter_text.get().strip().lower()
        year = self.filter_year.get()
        shown = 0
        for op in rows:
            if year != "Tutti" and op["data_operazione"][:4] != year:
                continue
            if needle and needle not in (op["isin"] + " " + (op["descrizione_titolo"] or "")).lower():
                continue
            net, gross, eur = D(op["totale_divisa"]), D(op["totale_con_fee"]), D(op["controvalore_euro"])
            div = op["divisa_titolo"] or "EUR"
            self.tree.insert("", "end", iid=str(op["id_operazione"]), values=(
                op["id_operazione"], op["data_operazione"], op["isin"], op["descrizione_titolo"],
                op["id_causale"], fmt_q(op["quantita"]), div, fmt(net), fmt(gross), fmt(eur),
                fx_text(cambio_implicito(gross, eur), div), f"{fmt(gross - net)} {div}"))
            self.sub_ops.add(op["id_operazione"], isin=op["isin"], divisa=div,
                             q=Decimal(0) if op["id_causale"] in (INTERESSI, DIVIDENDI) else D(op["quantita"]),
                             netto=net, fee=gross, eur=eur, oneri=gross - net)
            shown += 1
        self.count_lbl.config(text=f"{shown} di {len(rows)} operazioni")

    def refresh_report(self):
        for t in (self.rep_tree, self.sum_tree, self.int_tree, self.div_tree, self.fx_tree):
            clear_tree(t)
        for b in (self.sub_rep, self.sub_sum, self.sub_int, self.sub_div, self.sub_fx):
            b.reset()
        for a in report_summary():
            self.sum_tree.insert("", "end", iid=a["anno"], values=(
                a["anno"], a["n"], fmt(a["plus"]), fmt(a["minus"]), fmt(a["saldo"]),
                fmt(a["interessi"]), fmt(a["dividendi"])))
            self.sub_sum.add(a["anno"], n=Decimal(a["n"]), plus=a["plus"], minus=a["minus"],
                             saldo=a["saldo"], interessi=a["interessi"], dividendi=a["dividendi"])
        try:
            year = int(self.year.get())
        except ValueError:
            return
        rows, tot = report_year(year)
        for r in rows:
            self.rep_tree.insert("", "end", iid=r["isin"], values=(
                r["isin"], r["descrizione"], r["n"], fmt(r["vendite"]), fmt(r["costi"]),
                fmt(r["plus"]), fmt(r["minus"]), fmt(r["saldo"])))
            self.sub_rep.add(r["isin"], n=Decimal(r["n"]), ricavi=r["vendite"], costi=r["costi"],
                             plus=r["plus"], minus=r["minus"], saldo=r["saldo"])
        for k in ("plus", "minus", "saldo"):
            self.tot_vars[k].set(f"{fmt(tot[k])} EUR")
            color = self.COLOR_OK if tot[k] > 0 else self.COLOR_KO if tot[k] < 0 else "black"
            self.tot_lbls[k].configure(foreground=color)

        info = report_informativo(year)
        for tree, bar, var, chiave, nome in (
                (self.int_tree, self.sub_int, self.int_tot, "interessi", "interessi attivi"),
                (self.div_tree, self.sub_div, self.div_tot, "dividendi", "dividendi lordi")):
            blocco = info[chiave]
            for g in blocco["righe"]:
                iid = f"{g['isin']}|{g['divisa']}"
                tree.insert("", "end", iid=iid, values=(
                    g["isin"], g["descrizione"], g["divisa"], g["n"], fmt(g["valuta"]), fmt(g["eur"])))
                bar.add(iid, divisa=g["divisa"], n=Decimal(g["n"]), valuta=g["valuta"], eur=g["eur"])
            t = blocco["totali"]
            var.set(f"TOTALE {nome.upper()} {year}:  {fmt(t['eur'])} EUR   ({t['n']} {'incasso' if t['n'] == 1 else 'incassi'})"
                    if t["n"] else f"Nessun incasso di {nome} nel {year}.")
        blocco = info["divise"]
        for g in blocco["righe"]:
            self.fx_tree.insert("", "end", iid=g["divisa"], values=(
                g["divisa"], g["n_c"], fmt(g["q_c"]), fmt(g["eur_c"]), g["n_s"], fmt(g["q_s"]),
                fmt(g["eur_s"]), fmt(g["q_saldo"]), fmt(g["eur_saldo"])))
            self.sub_fx.add(g["divisa"], divisa=g["divisa"], n_c=Decimal(g["n_c"]), q_c=g["q_c"],
                            eur_c=g["eur_c"], n_s=Decimal(g["n_s"]), q_s=g["q_s"],
                            eur_s=g["eur_s"], q_saldo=g["q_saldo"], eur_saldo=g["eur_saldo"])
        t = blocco["totali"]
        self.fx_tot["car"].set(f"{fmt(t['eur_c'])} EUR")
        self.fx_tot["sca"].set(f"{fmt(t['eur_s'])} EUR")
        self.fx_tot["saldo"].set(f"{fmt(t['eur_saldo'])} EUR")

    def refresh_detail(self):
        clear_tree(self.det_tree)
        clear_tree(self.con_tree)
        self.sub_det.reset()
        self.sub_con.reset()
        y = self.detail_year.get()
        for r in sales_detail(None if y == "Tutti" else y):
            self.det_tree.insert("", "end", iid=str(r["id_operazione"]), values=(
                r["data_operazione"], r["id_operazione"], r["isin"], r["descrizione"],
                fmt_q(r["quantita"]), fmt(r["valore_vendita_euro"]), fmt(r["costo_lifo_euro"]),
                fmt(r["plus_minusvalenza"])))
            self.sub_det.add(r["id_operazione"], isin=r["isin"], q=D(r["quantita"]),
                             ricavo=D(r["valore_vendita_euro"]), costo=D(r["costo_lifo_euro"]),
                             pmv=D(r["plus_minusvalenza"]))

    def refresh_lots(self):
        clear_tree(self.lots_tree)
        self.sub_lots.reset()
        tot = Decimal(0)
        for n, r in enumerate(open_lots()):
            q, c = D(r["quantita_residua"]), D(r["costo_residuo_euro"])
            tot += c
            self.lots_tree.insert("", "end", iid=f"l{n}", values=(
                r["isin"], r["descrizione"], r["id_operazione"], r["data_lotto"],
                fmt_q(q), fmt(c), fmt(c / q, 4) if q else ""))
            self.sub_lots.add(f"l{n}", isin=r["isin"], q=q, costo=c)
        self.lots_lbl.config(text=f"Costo complessivo delle giacenze residue: {fmt(tot)} EUR")

    # ---- eventi ----------------------------------------------------------
    def on_detail_select(self, _e=None):
        clear_tree(self.con_tree)
        self.sub_con.reset()
        sel = self.det_tree.selection()
        if len(sel) != 1:          # con più vendite selezionate non si elencano i lotti
            return
        for n, c in enumerate(lots_consumed(sel[0])):
            self.con_tree.insert("", "end", iid=f"c{n}", values=(
                c["id_operazione_lotto"], c["data_lotto"], fmt_q(c["quantita"]), fmt(c["costo_euro"])))
            self.sub_con.add(f"c{n}", q=D(c["quantita"]), costo=D(c["costo_euro"]))

    def open_year_from_summary(self, e=None):
        iid = self.sum_tree.identify_row(e.y) if e is not None else ""
        if iid:
            self.year.set(iid)
            self.refresh_report()

    def clear_form(self):
        self.selected_id = None
        self._isin_applied = None
        for v in self.vars.values():
            v.set("")
        self.vars["data_operazione"].set(date.today().isoformat())
        self.vars["id_causale"].set("A")
        self.vars["divisa_titolo"].set("EUR")
        self.tree.selection_remove(self.tree.selection())
        self.update_preview()

    def on_select(self, _e=None):
        sel = self.tree.selection()
        if len(sel) != 1:
            if len(sel) > 1:
                self.selected_id = None
            return
        self.selected_id = int(sel[0])
        with db() as con:
            op = con.execute("SELECT * FROM operazioni WHERE id_operazione=?",
                             (self.selected_id,)).fetchone()
        if op:
            for k in CAMPI_CSV:
                self.vars[k].set(str(op[k]) if op[k] is not None else "")
            self._isin_applied = op["isin"]       # operazione esistente: nessuna proposta

    def duplicate(self):
        if self.selected_id is None:
            messagebox.showwarning("Selezione", "Seleziona prima una sola operazione.")
            return
        self.vars["id_operazione"].set("")
        self.selected_id = None
        self._isin_applied = self.vars["isin"].get().strip().upper()
        self.tree.selection_remove(self.tree.selection())
        self.status.set("Copia caricata nel modulo: modifica i campi e premi Salva (nuovo ID automatico).")

    def run_change(self, change, ok_msg):
        """Modifica + ricalcolo LIFO atomici. Ritorna (eseguito, risultato)."""
        try:
            res = apply_change(change, recalc=True)
            self.set_status(True, ok_msg)
            return True, res
        except LifoError as e:
            if messagebox.askyesno(
                    "LIFO non coerente",
                    f"{e}\n\nLa modifica NON è stata ancora salvata.\n"
                    "Vuoi salvarla comunque? (il report resterà non allineato "
                    "finché non correggi i dati e premi «Ricalcola LIFO»)",
                    icon="warning", default="no"):
                res = apply_change(change, recalc=False)
                self.set_status(False, str(e))
                return True, res
            return False, None

    def save(self):
        try:
            raw = {k: v.get() for k, v in self.vars.items()}
            old = self.selected_id
            done, new_id = self.run_change(lambda con: save_operation(raw, old, con),
                                           "Operazione salvata, LIFO ricalcolato.")
            if done:
                self.clear_form()
                self.refresh_all()
                if self.tree.exists(str(new_id)):
                    self.tree.see(str(new_id))
        except Exception as e:
            messagebox.showerror("Errore salvataggio", str(e))

    def delete(self):
        ids = [int(i) for i in self.tree.selection()]
        if not ids:
            messagebox.showwarning("Selezione", "Seleziona prima almeno un'operazione.")
            return
        if not messagebox.askyesno("Conferma", f"Eliminare {len(ids)} operazione/i selezionata/e?"):
            return
        try:
            done, _ = self.run_change(lambda con: delete_operations(ids, con),
                                      f"{len(ids)} operazione/i eliminata/e, LIFO ricalcolato.")
            if done:
                self.clear_form()
                self.refresh_all()
        except Exception as e:
            messagebox.showerror("Errore", str(e))

    def recalc(self, silent=False):
        try:
            n = recalculate_lifo()
            self.set_status(True, f"LIFO ricalcolato ({n} vendite).")
            self.refresh_all()
            if not silent:
                messagebox.showinfo("LIFO", "Ricalcolo completato.")
        except LifoError as e:
            self.set_status(False, str(e))
            if not silent:
                messagebox.showerror("Errore nel ricalcolo LIFO", str(e))

    def import_file(self):
        path=filedialog.askopenfilename(filetypes=[("CSV / TSV","*.csv *.tsv"),("Tutti","*.*")])
        if not path: return
        try: check=analyze_import_csv(path)
        except Exception as exc: messagebox.showerror("Controllo file non riuscito",str(exc)); return
        win=tk.Toplevel(self.root); win.title("Controllo e conferma importazione"); win.geometry("760x500"); win.transient(self.root)
        ttk.Label(win,text=f"File: {Path(path).name}",font=("TkDefaultFont",11,"bold")).pack(anchor="w",padx=12,pady=(12,4))
        ttk.Label(win,text=f"Operazioni da importare: {check['count']} · Duplicati identici ignorabili: {check['duplicate_count']} · Separatore: {repr(check['delimiter'])}").pack(anchor="w",padx=12)
        txt=tk.Text(win,height=16,wrap="word"); txt.pack(fill="both",expand=True,padx=12,pady=8)
        if check["errors"]:
            txt.insert("end","ERRORI TROVATI — importazione bloccata\n\n"+"\n".join(check["errors"]))
        else:
            txt.insert("end","Anteprima (data · tipo · codice · quantità):\n\n")
            if check.get("warnings"):
                txt.insert("end","DUPLICATI IDENTICI — verranno importati una sola volta:\n"+"\n".join(check["warnings"])+"\n\n")
            for sample in check["samples"]:
                txt.insert("end",f"Riga {sample[0]} · {sample[1]} · {sample[2]} · {sample[3]} · {sample[4]}\n")
            txt.insert("end","\nStesso ID già presente nel database = operazione sostituita; ID nuovo = operazione aggiunta.\n")
            txt.insert("end","Le righe ripetute identiche nello stesso file vengono importate una sola volta.\n")
            txt.insert("end","Creare un backup prima di procedere è consigliato.")
        txt.configure(state="disabled"); bar=ttk.Frame(win,padding=10); bar.pack(fill="x")
        ttk.Button(bar,text="Chiudi",command=win.destroy).pack(side="right",padx=4)
        if not check["errors"] and check["count"]:
            def confirm():
                win.destroy()
                try:
                    done,n=self.run_change(lambda con:import_csv(path,con),"Importazione completata, LIFO ricalcolato.")
                    if done:
                        self.refresh_all()
                        messagebox.showinfo("Importazione",f"{n} operazioni importate/sostituite. Duplicati identici ignorati: {check['duplicate_count']}.")
                except Exception as exc:
                    messagebox.showerror("Importazione non riuscita",str(exc))
            ttk.Button(bar,text="Conferma importazione",command=confirm).pack(side="right",padx=4)

    def _print_to_html(self,title,exporter,initial):
        path=filedialog.asksaveasfilename(defaultextension=".html",initialfile=initial,filetypes=[("Documento HTML stampabile","*.html")])
        if not path:return
        try:
            exporter(path); webbrowser.open(Path(path).resolve().as_uri())
            messagebox.showinfo(title,"Documento creato e aperto nel browser.\nUsa «Stampa / Salva come PDF» nella pagina aperta.")
        except Exception as exc:messagebox.showerror("Errore creazione documento",str(exc))

    def print_operations(self):
        y=self.filter_year.get(); self._print_to_html("Elenco operazioni",lambda p:export_html_operations(p,None if y=="Tutti" else y),f"elenco_operazioni_{y.lower()}.html")
    def print_annual(self):
        if not self._conferma_lifo_allineato():return
        try:y=int(self.year.get())
        except ValueError:messagebox.showwarning("Anno","Indica un anno valido.");return
        self._print_to_html("Report annuale",lambda p:export_html_annual(p,y),f"report_lifo_{y}.html")
    def print_sales(self):
        if not self._conferma_lifo_allineato():return
        y=self.detail_year.get(); year=None if y=="Tutti" else int(y)
        self._print_to_html("Dettaglio vendite",lambda p:export_html_sales(p,year),f"dettaglio_vendite_{year or 'tutti'}.html")
    def print_lots(self):
        if not self._conferma_lifo_allineato():return
        self._print_to_html("Lotti aperti",export_html_lots,"lotti_aperti.html")

    def export_lots_csv(self):
        path=filedialog.asksaveasfilename(defaultextension=".csv",initialfile="lotti_aperti.csv",filetypes=[("CSV","*.csv")])
        if not path:return
        try:
            with open(path,"w",newline="",encoding="utf-8-sig") as f:
                w=csv.writer(f,delimiter=";");w.writerow(["ISIN","Descrizione","ID lotto","Data lotto","Quantità residua","Costo residuo EUR","Costo unitario EUR"])
                for r in open_lots():
                    q,c=D(r["quantita_residua"]),D(r["costo_residuo_euro"])
                    w.writerow([r["isin"],r["descrizione"],r["id_operazione"],date_it(r["data_lotto"]),qty_csv(q),money_csv(c),money_csv(c/q) if q else ""])
            messagebox.showinfo("Esportazione",f"File creato:\n{path}")
        except Exception as exc:messagebox.showerror("Errore",str(exc))

    def backup_file(self):
        path=filedialog.asksaveasfilename(defaultextension=".sqlite3",initialfile=f"pmv_lifo_backup_{date.today():%Y%m%d}.sqlite3",filetypes=[("Backup PMV LIFO","*.sqlite3"),("Tutti i file","*.*")])
        if not path:return
        try:backup_database(path);messagebox.showinfo("Backup completato",f"Copia creata:\n{path}")
        except Exception as exc:messagebox.showerror("Backup non riuscito",str(exc))

    def restore_file(self):
        path=filedialog.askopenfilename(filetypes=[("Backup PMV LIFO","*.sqlite3 *.db"),("Tutti i file","*.*")])
        if not path:return
        if not messagebox.askyesno("Conferma ripristino","Il ripristino sostituirà tutti i dati attuali. Verrà prima creato un backup automatico. Continuare?",icon="warning"):return
        try:
            safety=DB_PATH.with_name(f"pmv_lifo_pre_ripristino_{datetime.now():%Y%m%d_%H%M%S}.sqlite3")
            backup_database(safety);restore_database(path);init_db();self.recalc(silent=True);self.refresh_all()
            messagebox.showinfo("Ripristino completato",f"Archivio ripristinato. Copia precedente:\n{safety}")
        except Exception as exc:messagebox.showerror("Ripristino non riuscito",str(exc))

    def export_file(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="operazioni.csv",
                                            filetypes=[("CSV", "*.csv")])
        if path:
            try:
                export_operations(path)
                messagebox.showinfo("Esportazione", f"File creato:\n{path}")
            except Exception as e:
                messagebox.showerror("Errore", str(e))

    def _conferma_lifo_allineato(self):
        """Se il LIFO non è allineato i report riflettono l'ultimo calcolo riuscito."""
        if self.lifo_ok:
            return True
        return messagebox.askyesno(
            "LIFO non allineato",
            "Il LIFO non è allineato con le operazioni attuali: il report conterrebbe "
            "dati dell'ultimo calcolo riuscito, potenzialmente obsoleti.\n\nEsportare comunque?",
            icon="warning", default="no")

    def export_storico(self):
        y = self.detail_year.get()
        year = None if y == "Tutti" else int(y)
        if not self._conferma_lifo_allineato():
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"storico_vendite_{year or 'tutti_gli_anni'}.csv")
        if not path:
            return
        try:
            n = export_storico_vendite(path, year)
            messagebox.showinfo("Storico vendite", f"{n} vendite esportate in:\n{path}")
        except Exception as e:
            messagebox.showerror("Errore esportazione", str(e))

    def export_report_csv(self):
        if not self._conferma_lifo_allineato():
            return
        try:
            year = int(self.year.get())
        except ValueError:
            messagebox.showwarning("Anno", "Indica un anno valido.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile=f"report_pmv_{year}.csv",
                                            filetypes=[("CSV", "*.csv")])
        if path:
            try:
                export_report(path, year)
                messagebox.showinfo("Report esportato", path)
            except Exception as e:
                messagebox.showerror("Errore report", str(e))


def main():
    if tk is None:
        raise SystemExit("Tkinter non è disponibile in questa installazione di Python.")
    init_db()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
