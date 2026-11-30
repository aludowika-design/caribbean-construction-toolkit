# Contributing

Thanks for helping. Construction calculations affect safety, so the bar is: **tested, traceable, and honest about limits**.

## Setup
```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

## Rules for pull requests
1. **Tests first.** Every new or changed calculation needs a test with a hand-checkable example.
2. **SI units**, declared on every variable. Never mix unit systems in one function.
3. **One code family per design:** Eurocode (EN 1990 to 1998) *or* US (ACI 318, ASCE 7, IBC, AISC 360, NFPA 13, ASHRAE). Never mix in one result.
4. **No copied code text.** Cite clause numbers and implement the method in your own words. Contributors must check against their own licensed copy.
5. **Never invent clauses.** If you could not verify a clause, write `clause to be verified`.
6. **Every output is a DRAFT.** Keep the DRAFT stamp; never add seals, stamps, signatures or licence numbers.
7. **No private data.** No client names, addresses, real prices, contracts, site photos, keys or personal paths. Price examples go in `*_SAMPLE.csv` and must be marked "example values, not real prices".
8. Keep pull requests small and describe *what* changed and *how you checked it*.

## Reporting bugs
Open an issue with the inputs, the output you got, and the output you expected (with your source).
