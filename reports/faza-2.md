# Faza 2 – puna obrada: izveštaj

Stanje 3. 12. 2026. Svih 2.555 epizoda (2.538 redovnih i 17 specijala, 371 h zvuka) ima transkript,
govornike, opis sa kadrovima i indeks. Uslov iz PLAN-a (najmanje 98%) je ispunjen. Specijale 10006 i
10007 (snimanje i gegovi) si izbacio. Tačke 4 i 5 plana (rast registra i drugi prolaz za imena) nisu
urađene i predlažem ih za sledeći korak.

## Mere

| Mera | Prag | Rezultat | Ocena |
| --- | --- | --- | --- |
| Epizode sa svim koracima | ≥ 98% | **2.555 / 2.555** | da |
| Nastavak posle prekida | bez ponavljanja | pad mini PC-a 18. 11., restarti workera, pukle SSH veze: ništa nije rađeno dvaput | da |
| Obzir prema deljenim servisima | 1 deo Whisper-u, pauza 18:55–20:00 | poštovano; izuzeci samo uz tvoje odobrenje (635, 919, `fetch-video` proba) | da |

## Tok

- **Trajanje:** worker je radio od 17. 11. do 2. 12. (~16 dana). U pilotu sam procenio oko nedelju dana;
  razlika je skoro sva u čekanju na toplotu (ispod).
- **Whisper:** 18.596 zahteva, 205 h rada za 371 h zvuka (1,8× prosečno). Na hladnom hardveru 2,4–2,8×,
  na vrućem 1,4–1,7×.
- **Petlje:** 1.613 delova je ponovljeno u kraćim komadima, 23 su ostala nerešena (uglavnom u tri loše
  epizode). Izbačeno je 11.640 halucinacija („Hvala na gledanju“ i slično) od 470.616 segmenata.
- **Specijali** (10008–10019, 30–68 min) su išli najsporije: 10009 je sam trajao 1,8 h, jer pesme
  teraju Whisper u ponavljanje. Transkripti su izvezeni za tvoje čitanje.

## Toplota

Najveći problem faze. Worker beleži temperature svakog minuta (25.756 zapisa).

| Komponenta | Šta se desilo | Rešenje |
| --- | --- | --- |
| Disk (NVMe) | do 87 °C; worker je čekao 50–65% vremena | uklonjen `pcie_aspm=off` (21. 11.), dva ventilatora: sada 58–63 °C |
| RAM (DDR5, spd5118) | 97–103 °C pod Whisper-om, kritično je 85 | limit 80 °C, provera pre **svakog** zahteva Whisper-u, ne samo pre epizode |
| Procesor / grafička | do 90 / 87 °C | u granicama, limiti 90 / 95 nisu smetali |

- Sa RAM limitom worker čeka oko 35–40% vremena, ali je i Whisper brži na hladnijem, pa je razlika u
  propusnosti mala: 8–10 epizoda na sat sa limitom, 8–9 bez njega uz RAM na 97–99 °C.
- Od 27. 11. stanje „vruće“ se beleži samo dok worker stvarno čeka, pa je procenat u `progress.sh`
  tačan. Stariji zapisi ga precenjuju.
- **Predlog:** hladnjaci na RAM modulima. To je jedina preostala kočnica, i važna je za fazu 5 ako
  bude još Whisper posla.

## Opisi (obogaćivanje)

- Svih 2.557 epizoda ima opis modelom **Sonnet 5.5 sa kadrovima** (jedan kadar na 10 s), preko
  Message Batches API-ja, u 27 paketa.
- Tokeni: 72,5 M ulaznih, 3,6 M izlaznih, **oko 90 $** ukupno (procena iz pilota bila je ~42 $
  bez kadrova; kadrovi su udvostručili cenu, a donose vizuelne gegove koje transkript ne vidi).
- Nijedan zahtev u paketima nije pao. Tri epizode (117, 1048, 2117) bile su preskočene zbog greške u
  izvlačenju kadrova na samom kraju snimka; ispravljeno i poslato posebno.
- Za epizode 1–246 i još 28 drugih video je naknadno skinut (`fetch-video`, 271 video, bez greške).

## Problemi i rešenja

| Epizoda / deo | Problem | Rešenje |
| --- | --- | --- |
| 635 | prazan audio posle pada mini PC-a 18. 11. (baza je zapisala „gotovo“, fajl nije stigao na disk) | ponovo skinuto; korak se sada označava gotovim tek posle `os.sync()` |
| 919 | YouTube traži potvrdu godina | ti si ručno skinuo mp4, uvezen jednokratnom skriptom |
| 2046 | 403 sa YouTube-a | prošao u kasnijem pokušaju |
| preuzimanja | YouTube povremeno odbija | pauza 20–30 s između snimaka, rastuća pauza dok odbija; kolačići nisu bili potrebni |
| `fetch-video` | nije poštovao dnevnu pauzu | sada poštuje |
| kadrovi | poslednji kadar 0,03 s pre kraja snimka ruši ffmpeg | bez kadra u poslednjih 0,5 s |
| reindeksiranje | pukla SSH veza usred posla | ništa izgubljeno; posao se nastavlja bez ponavljanja |

## Kontrola kvaliteta

Automatske provere iz plana, nad svih 2.557 epizoda:

- **Premalo teksta za trajanje** (ispod polovine medijane od 750 znakova u minuti): 11 epizoda.
  - Tvoja provera: sve su ispravne. 820, 2386, 328 i 475 su skoro nemi (Sveti Nikola, nemi film,
    likovi koji ćute); 1169 i 2298 imaju titlovan razgovor na ekranu; 309 je pevan; 1237, 1238, 1616
    i 1350 imaju normalan dijalog. Whisper je u nemim epizodama vraćao halucinacije („Hvala na
    sviđanju“), što je očekivano kad nema govora.
  - Za tihe epizode tvoji opisi su upisani kao napomene (`seed/notes.yaml`), pa ih pretraga nalazi i
    bez transkripta.
- **Ista rečenica tri puta zaredom:** 0 epizoda.
- **Više od 30% segmenata „drugi“:** 2 epizode, 328 i 820, iste kao gore.
- **Uzorak od 20 za tvoj pregled:** umesto njega pročitao si svih 19 specijala; nalazi su u „Govornici“.

## Govornici

**Greška nađena u tvojoj proveri specijala:** svaki segment je dobijao najbliži od pet glasova, pa su
gosti (Dule poštar, Biljan Ristić, Jagoda) i Čvarkov iz prve sezone ili dok imitira završavali kao
Grof Sekereši ili Živica Kiždobranski. Poređenje sa opisima: 68% oznaka Grofa i 78% oznaka Živice
bilo je u epizodama gde ih nema. Sada se glas sporednog lika koristi samo gde opis kaže da je lik na
ekranu; ponovo izračunato za 2.402 epizode:

| | Pre | Posle |
| --- | --- | --- |
| Grof Sekereši | 10.370 segmenata | 3.403 (samo u 250 epizoda gde je na ekranu) |
| Živica Kiždobranski | 8.077 | 1.970 (305 epizoda) |
| drugi | 3.367 | 6.200 |

Ostaju greške u epizodama gde sporedni lik zaista jeste (gost u 10012 kao Grof, Čvarkov sa babom u
10019 kao Živica). Nova epizoda dobija sporedne glasove tek posle opisa (`run --steps speakers --force`).

Raspodela posle ispravke:

| Glumac / lik | Segmenata | Sati |
| --- | --- | --- |
| Čvarkov | 115.780 | 103,4 |
| Torbica | 122.654 | 106,3 |
| Boškić | 83.096 | 71,8 |
| Grof Sekereši | 3.403 | 3,4 |
| Živica Kiždobranski | 1.970 | 1,8 |
| drugi (muzika, reklame, gosti) | 6.200 | 6,4 |
| bez oznake (< 1,5 s) | 137.223 | 34,7 |

## Indeks

- 60.641 prozora za pretragu (transkript + delovi opisa), sve ugrađeno sa bge-m3 na procesoru.
- Pretraga u Claude Desktop-u preko MCP-a: rezultati sada nose `has_description`, a uputstvo serveru
  opisuje postupak traženja u šest koraka.

## Nije urađeno iz plana

1. **Rast registra (tačka 4):** lista nepoznatih imena iz opisa, sa brojem pojavljivanja, za tvoje
   odobravanje. Podaci postoje u opisima; treba komanda `quality-report`.
2. **Drugi prolaz za imena (tačka 5):** tabela `mentions` posle rasta registra.
3. **Uzorak od 20** (tačka 6), vidi gore.

## Predlog za sledeće korake

1. `quality-report` + tačke 4 i 5, pa zatvaranje faze 2.
2. Hladnjaci na RAM-u pre bilo kakve nove masovne transkripcije.
