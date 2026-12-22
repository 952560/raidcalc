# raidcalc

Ein kleines RAID-/Speicher-Berechnungs-Tool für die Kommandozeile.

Gib Größe einer Festplatte und deren Anzahl vor, und `raidcalc` zeigt dir **Brutto- und
Netto-Kapazität**, die **Effizienz** und wie viele **Festplattenausfälle** das Array
überlebt — für RAID 0, 1, 5, 6 und 10.

![CI](https://github.com/952560/raidcalc/actions/workflows/ci.yml/badge.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Nur die **Python-Standardbibliothek** — keine Abhängigkeiten, läuft überall dort, wo es
Python 3 gibt.

```console
$ python raidcalc.py 2.4TB x6 --raid 5
RAID level : RAID 5
Disks      : 6 x 2.18 TiB  (min 3 for RAID 5)
Raw capacity   : 13.10 TiB  (14400000000000 bytes)
Usable capacity: 10.91 TiB  (12000000000000 bytes)
Efficiency     : 83.3% of raw
Redundancy     : survives up to 1 simultaneous disk failure(s)
```

## Installation

**Ohne Installation** (einfach ausführen):
```bash
git clone https://github.com/952560/raidcalc.git
cd raidcalc
python3 raidcalc.py 2.4TB 6 --raid 5
```

**Über pip aus dem Verzeichnis:**
```bash
cd raidcalc
pip install .
raidcalc 8TB 12 --raid 6 --spares 2 --fail 1
```

**Direkt von GitHub (Python ≥ 3.11):**
```bash
pip install "git+https://github.com/952560/raidcalc.git"
raidcalc 4TB 4 --raid 10 --json
```

## Bedienung

```
raidcalc <Größe> <Anzahl> [--raid LEVEL] [--spares N] [--json]
```

| Flag       | Bedeutung                                                        |
|------------|------------------------------------------------------------------|
| `Größe`    | Größe pro Platte: `2.4TB`, `100GB`, `512MiB`, `1024` (Bytes)     |
| `Anzahl`   | Anzahl der Platten — eine Zahl (`6`) oder `x6` / `6x`            |
| `--raid`   | RAID-Level `0`, `1`, `5`, `6`, `10` (Standard: `5`)              |
| `--spares` | Anzahl Hot-Spares (reserviert, nicht in der Netto-Kapazität)     |
| `--fail N` | Simuliere N ausgefallene Platten: hält das Array, bei welcher Ausbaufähigkeit? |
| `--json`   | Ausgabe als JSON (z. B. für Skripte)                             |

### Beispiele
```bash
raidcalc 12TB 6   --raid 5                       # 12-TB-Platten, 6-fach, RAID 5
raidcalc 2.4TB x4 --raid 6 --spares 1            # 1 Hot-Spare
raidcalc 8TB 12   --raid 6 --fail 2              # hält das Array 2 Ausfälle?
raidcalc 4TB 4    --raid 10 --json               # Ausgabe als JSON
```

## RAID-Formeln (identische Platten)

| Level  | Netto-Kapazität      | Überlebt (Festplatten) | Minimum |
|--------|----------------------|------------------------|---------|
| RAID 0 | `n × Größe`          | 0 (kein Schutz!)       | 2       |
| RAID 1 | `1 × Größe`          | `n – 1`                | 2       |
| RAID 5 | `(n – 1) × Größe`    | 1                      | 3       |
| RAID 6 | `(n – 2) × Größe`    | 2                      | 4       |
| RAID 10| `(n / 2) × Größe`    | `n / 2` (1 pro Spiegelpaar) | 4 (gerade) |

> ⚠️ **Achtung: Die Netto-Kapazität ist eine idealisierte Schätzung.** Dateisystem- und
> RAID-Metadaten sowie SSD-Overhead (z. B. für Wear-Leveling) sind nicht eingerechnet.
> Für die Planung sind die tatsächlichen Werte deines RAID-Controllers oder von ZFS maßgeblich.
>
> In den Formeln ist `n` die Anzahl der **aktiven** Platten. Hot-Spares werden
> mit `--spares` separat angegeben, nicht von `n` abgezogen. Beispiel: Bei sechs
> Platten mit je 2,4 TB, davon eine Hot-Spare, ergibt
> `raidcalc 2.4TB 5 --raid 5 --spares 1` eine geschätzte Netto-Kapazität von
> 9,6 TB (8,73 TiB) vor den genannten Abzügen.

## Entwicklung

```bash
python -m pytest -q          # Tests laufen
```

Das Projekt ist bewusst minimal gehalten: eine einzige Datei (`raidcalc.py`), eine Testdatei
(`test_raidcalc.py`) und eine CI-Config (`.github/workflows/ci.yml`).

## Lizenz

[MIT](LICENSE)
