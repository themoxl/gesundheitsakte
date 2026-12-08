"""Shared code of the medication area (agent F owns ``medications`` and ``pharmacy``).

Not a plugin (no ``plugin.py``): discovery skips it, both modules import from here instead of importing each
other (docs/architecture.md §1 forbids module-to-module imports; this package is the documented exception
for the two modules of the same owner).

* :mod:`.codes`     PZN / PPN / GTIN (NTIN) check digits and conversions
* :mod:`.barcodes`  package codes: IFA DataMatrix (securPharm), GS1 DataMatrix, Code 39 PZN, EAN/NTIN
* :mod:`.expiry`    expiry dates (month precision), "use within N days after opening", expiry states
* :mod:`.schedule`  BMP-style dose schedule ("1-0-1/2-0") parsing and daily amount
* :mod:`.units`     dose/stock unit normalisation (BMP ``du`` codes, "Stück"/"Tabletten" ...)
* :mod:`.models`    shared tables: ``medcommon_pzn`` (local PZN name cache) and ``medcommon_supply``
                    (supply read model: written by medications (schedule) and pharmacy (stock))
* :mod:`.supply`    supply sync helpers + "Reichweite" (days of supply) maths
* :mod:`.pzn`       PZN cache service

Hard boundary (plan.md §8, thea.md §11): everything here records and computes facts from what the user
entered (e.g. "Bestand reicht laut Schema bis …"). No dosing suggestions, no next-dose times, no interaction
checks.
"""
