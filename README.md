# Caribbean Construction Toolkit

Open-source Python calculation modules, Claude Code agents and skills, and document templates for design and cost work on buildings in the Caribbean: hurricane wind, salt-air exposure, flood-prone and near-sea-level sites.

> **DRAFT ONLY.** Every calculation, drawing, model and report this toolkit produces is a draft. It **must be reviewed and sealed by a licensed architect or professional engineer** before it is used for a permit, tender or construction. The toolkit never creates seals, stamps, signatures or licence numbers, and you must never add fake ones. Code clause numbers are references only: **check every clause against your own licensed copy of the code** and your local authority's rules.

## Features

| Area | Modules (`engine/`) |
|---|---|
| Loads | `loads.py` (dead, live, hurricane wind to EN 1991-1-4 or ASCE 7, roof and canopy uplift) |
| Structure | `concrete.py`, `steel.py`, `timber.py`, `frame.py` (2D/3D frame analysis with PyNite), `foundations.py`, `retaining.py` |
| Civil | `hydraulics.py` (stormwater, plumbing), `pavement.py` |
| MEP | `mep.py` (electrical loads, plumbing, HVAC, sprinklers), `route_mep.py` |
| BIM / CAD | `bim.py` (IFC via IfcOpenShell), `cad_standards.py` and `drawing_foundation.py` (DXF via ezdxf), `blueprint.py`, `clash.py`, `code_check.py` |
| Quantities and cost | `quantities.py`, `cost.py` (USD with a second currency), `schedule.py` (CPM), `fived.py` (3D + time + cost) |
| Reports and visuals | `report.py` (PDF/DOCX calc reports with DRAFT stamp), `viewer.py`, `render.py`, `blender/` |
| Utilities | `peek.py` (read big files safely), `redact.py` (mask personal data) |

- **Claude Code agents** (`.claude/agents/`): structural, MEP, geotechnical/civil, quantity surveyor, cost estimator, planner, CAD drafter, BIM/MEP modeler, clash coordinator, QA/QC, document controller, an independent **checker**, and more.
- **Claude Code skills** (`.claude/skills/`): step-by-step workflows such as `footing-design`, `hurricane-wind-loads`, `pool-shell-design`, `quantity-takeoff-boq`, `cost-estimate`, `cpm-schedule`, `calc-report`, `clash-detection`.
- **Templates** (`templates/`): BOQ, calc report, coordination report, ITP checklist, method statement, RFI, site report, and a title block with an **empty** seal box.

## Install

Python 3.12 is recommended.

```bash
git clone https://github.com/<your-account>/caribbean-construction-toolkit.git
cd caribbean-construction-toolkit
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

To use the agents and skills, open the folder in [Claude Code](https://claude.com/claude-code). They are picked up from `.claude/` automatically.

## Quick example

```python
from engine import cost

rates = cost.load_rates()          # uses data/unit_rates.csv if you made one, else the SAMPLE file
print(len(rates), "rate codes loaded")
```

Each module also has a command line. Run `python engine/<module>.py --help`.

## Demo project

`projects/DEMO_villa/` is a fictional single-storey villa on a fictional site, with every number made up. It shows the folder layout (`01_brief` to `10_site`) and example inputs and outputs for calcs, BOQ, cost, schedule and reports. `projects/_TEMPLATE/` is an empty project to copy for your own work.

## Your own data

- **Prices.** `data/unit_rates_SAMPLE.csv` holds **example values, not real prices**. Put your own rates in `data/unit_rates.csv`. That file is git-ignored, so it never gets published.
- **Exchange rate.** Set your own rate in `data/exchange_rates.csv`.
- **Local rules.** `data/code_rules/caribbean_template.yaml` is a blank planning-rule template. Fill it in from your local planning authority. Every clause is marked "to be verified" until you do.
- **Projects.** Real projects go in `projects/<NAME>/`, which is git-ignored except the demo and template.

## Limitations

- These are design aids, not certified software. Results have not been validated by any authority.
- Only part of each code is covered. Missing load cases, combinations or checks are listed as "required inputs" rather than guessed.
- Site data (soil, wind speed, seismic zone, exposure class, flood level) must come from your own surveys and the local authority.
- Unit rates and exchange rates are samples. Replace them before you use any cost output.
- Blender, SketchUp and the optional MCP integrations need separate installs and are not required for the tests.

## Disclaimer

This software is provided "as is" under the MIT licence, without warranty of any kind. The authors accept no liability for designs, quantities, costs or decisions based on it. All outputs are **drafts that must be reviewed and sealed by a licensed architect or engineer**. Never fake a seal, stamp, signature or licence number. Check every code clause against your own licensed copy of the code.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE)
