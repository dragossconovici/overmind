# Overmind — XAUUSD

Strumento personale di analisi dell'oro: bias Weekly / Daily / H4, probabilità misurate con un backtest,
zone SMC (order block, FVG, liquidità), macro (FRED), posizionamento dei fondi (CFTC COT)
e spiegazione in italiano generata da Gemini. Costo: zero.

```
GitHub Actions (ogni 4h) ──► engine/ (Python, solo standard library)
                               ├─ prezzi: Twelve Data (spot) → fallback Yahoo GC=F
                               ├─ macro: FRED (DFII10, DGS2, DTWEXBGS)
                               ├─ smart money: CFTC COT (managed money)
                               ├─ struttura/zone/punteggio (deterministico)
                               └─ Gemini: solo spiegazione testuale
                            ──► site/data/analysis.json + history.json
Cloudflare Pages ──► site/ (HTML/JS statico)
```

## Avvio in locale

```bash
copy .env.example .env      # poi inserisci le chiavi
python -m unittest discover -s tests
python -m engine.run
python -m http.server 8765 --bind 127.0.0.1 --directory site
```
Apri http://127.0.0.1:8765

## Chiavi gratuite

| Variabile | Dove | Obbligatoria |
|---|---|---|
| `FRED_API_KEY` | fred.stlouisfed.org → My Account → API Keys | sì (macro) |
| `GEMINI_API_KEY` | aistudio.google.com → Get API key | no (solo testo IA) |
| `TWELVEDATA_API_KEY` | twelvedata.com (piano Basic gratuito) | no (prezzi spot) |

Senza una chiave il sito funziona lo stesso: la fonte risulta "Non configurata" nel banner
e i fattori corrispondenti vengono esclusi (l'accordo tra i fattori scende di conseguenza).

## Messa online

1. Crea un repository **pubblico** su GitHub (minuti di Actions illimitati, necessari per
   controllare il calendario ogni 15 minuti) e carica questa cartella. Le chiavi restano
   nei Secrets: non sono mai nel codice né visibili ai visitatori.
2. Repository → Settings → Secrets and variables → Actions → aggiungi i 3 secret sopra.
   (Opzionale: variabile `GEMINI_MODEL` per cambiare modello.)
3. Actions → `analyze` → **Run workflow** per la prima esecuzione.
4. Cloudflare → Workers & Pages → Create → Pages → collega il repository.
   Build command: *(vuoto)* · Output directory: `site`.
5. L'Action controlla ogni 15 minuti: fa l'analisi completa ogni ~4 ore e circa 20 minuti
   dopo ogni notizia USD ad alto impatto; altrimenti termina in pochi secondi senza pubblicare.
6. **Timer affidabile (consigliato):** il cron di GitHub salta molti avvii. Crea un Worker Cloudflare
   separato (`overmind-timer`) con il codice di `scheduler/worker.js`, cron `*/15 * * * *` e il secret
   `GH_TOKEN`: token GitHub *fine-grained*, solo questo repository, solo permesso Actions read/write.

## Eventi ad alto impatto

Fonte: export JSON settimanale di ForexFactory (eventi USD "High"). Per ogni evento:
scenario condizionale (dato sopra le attese → rialzista/ribassista per l'oro e perché),
inclinazione di Overmind con confidenza limitata al 65%, reazione reale dell'oro a 1h/4h,
esito ✓/✗ e accuratezza complessiva. Dopo l'uscita, la reazione del prezzo diventa il fattore
"Notizia recente" nel punteggio Daily/H4 (per 24h). Il feed non contiene il dato effettivo:
conta la reazione del mercato. Un evento visto per la prima volta dopo l'uscita non viene
valutato (nessuna previsione registrata prima).

## Rotture di struttura (Daily e H4)

Pannello "Rotture di struttura" nella sezione Analisi e frecce sul grafico (W/D/H4):

- **BOS** = chiusura oltre l'ultimo swing nella direzione del trend (continuazione).
- **CHoCH** = chiusura oltre l'ultimo swing contro il trend: possibile cambio da rialzista a
  ribassista o viceversa. Se dopo un CHoCH arriva un BOS nella stessa direzione, l'inversione
  è "confermata".
- **Prossimi livelli di rottura**: l'ultimo massimo e minimo di swing non ancora rotti. Per
  ognuno il sito dice se una chiusura oltre quel livello sarebbe un BOS o un CHoCH; sul grafico
  sono le linee oro puntinate.
- Una rottura recente (ultime 3 candele Daily / 6 candele H4) compare anche come avviso nel
  verdetto in alto. Conta solo la chiusura della candela, non la spike.

## Previsioni (settimana in corso o successiva)

Sezione separata del sito (`#previsioni`), calcolata in `engine/forecast.py`.
Da lunedì a venerdì (fino alla chiusura delle 21:00 UTC) mostra la settimana in corso, aggiornata a ogni
analisi con un range che si stringe verso venerdì; dalla chiusura in poi passa alla settimana successiva.

- **Probabilità di rialzo** = modello di prezzo Daily (`engine/calibration.py`): ultima rottura di struttura, letta
  al contrario, più momentum. Si avvicina al 50% man mano che la settimana finisce.
  - Da 57% in su la settimana è "rialzista", da 45% in giù "ribassista", altrimenti "equilibrata"
    (la frequenza normale di rialzo è 55%, quindi un segnale ribassista è raro).
  - *Analoghi storici*, macro e COT sono solo contesto: nel backtest peggioravano la previsione.
- **Range 68% / 95%** dalla volatilità settimanale dell'ultimo anno, allargato del 15% se in
  calendario ci sono CPI, PCE, NFP o decisioni Fed.
- **Scenari** con livelli dalle zone W/D, fattori principali, eventi in arrivo, lettura IA.
- **Track record**: conta l'ultima previsione fatta prima dell'apertura della settimana, congelata e
  verificata alla chiusura (direzione, chiusura dentro il range 68% e confronto
  con la semplice frequenza storica) in `site/data/forecast_history.json`.

## Quadro, accordo e probabilità

- **Quadro** (rialzista/ribassista): somma dei voti dei fattori, da −2 a +2 (`engine/scoring.py`). Descrive la situazione.
- **Accordo tra i fattori** (prima chiamato "confidenza"): `copertura dati × (60% accordo + 40% forza)`.
  Non è una probabilità.
- **Probabilità di rialzo**: misurata sullo storico (`engine/calibration.py`). Solo il Daily ha un vantaggio, piccolo;
  Weekly e H4 mostrano la frequenza normale e il sito scrive "nessun vantaggio".

## Backtest

```bash
python -m research.fetch_history
python -m research.backtest
python -m research.robustness
python -m research.forecast_check
```

Walk-forward 2009–2026 (H4: solo 2025–2026) con le stesse funzioni del motore e i dati visibili solo dalla loro data di
pubblicazione. Confronto con la frequenza storica di rialzo, non con il 50%. Risultati di dicembre 2026:

- Il punteggio complessivo non batte la frequenza storica su nessun timeframe, nemmeno quando l'accordo è alto.
- Struttura Daily: seguirla rende meno della media in entrambi i periodi (t −1,7 e −2,0) e in 15 anni su 18. Usata al
  contrario insieme al momentum migliora la previsione dell'1% circa (Brier, dal 2018). Con le date mescolate il caso
  fa altrettanto bene 1 volta su 120.
- Vecchia formula settimanale: −1,5% rispetto alla frequenza storica. Nuova: +1,0% (t 1,5: incoraggiante, non provato).
- Range settimanali: 69,7% delle chiusure nel range 68%, 92,7% nel range 95%.
- Limiti: future GC=F, costi di trading esclusi, fattore "notizia recente" non testabile (manca un archivio gratuito).

## Sicurezza (cosa è stato fatto e testato)

- **Nessun backend esposto**: il sito è statico, non c'è server da attaccare né database.
- **Chiavi API** solo nei GitHub Secrets / `.env` (ignorato da git). Mai nel sito.
  Gli errori HTTP non includono mai URL o header; ogni messaggio passa da `redact()`;
  l'Action blocca la pubblicazione se trova una chiave nei file di output.
  Testato con chiavi finte: nessuna fuga.
- **Client HTTP**: solo HTTPS, solo host in allowlist (anche sui redirect), timeout,
  limite dimensione risposta. Test contro SSRF (metadata 169.254.x, porte, credenziali nell'URL).
- **XSS**: tutto il contenuto (anche il testo IA) è inserito con `textContent`, mai `innerHTML`.
  CSP restrittiva (`script-src 'self'` + solo TradingView, niente inline). Testato iniettando
  payload `<img onerror>` / `<script>` in ogni campo: nessuna esecuzione.
- **Robustezza**: risposte API malformate testate con fuzzing (3.000 risposte casuali × 4 fonti):
  zero crash. Una sezione con dati corrotti non blocca il resto della pagina.
- **Calendario**: titoli e valori del feed validati con whitelist di caratteri (anche perché
  finiscono nel prompt dell'IA: niente prompt injection via titoli); feed malformati testati
  con fuzzing (3.000 risposte casuali): zero crash.
- **Output IA** validato: schema JSON, tipi, lunghezze, caratteri di controllo/bidi rimossi.
- **Supply chain**: zero dipendenze Python; libreria grafico (Lightweight Charts 4.2.0) inclusa
  in locale e verificata contro il pacchetto npm (sha256 `46fc6953…dd28c2bdf`);
  GitHub Action fissata per SHA; permessi del workflow minimi.
- **Header HTTP** (`site/_headers`): CSP, frame-ancestors none, nosniff, no-referrer, HSTS.

## Stato delle fonti sul sito

Ogni fonte ha uno stato: OK, Parziale (dati salvati dell'ultima esecuzione riuscita),
Non disponibile, Non configurata. Il banner in alto segnala anche se l'Action è ferma
(dati più vecchi di 5 ore) o se mancano i prezzi (viene mostrata l'ultima analisi valida).
