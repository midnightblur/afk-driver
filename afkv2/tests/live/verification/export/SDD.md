# SDD: export the tools

## §8 Modules

| Module | Purpose | Public interface |
|--------|---------|------------------|
| app/tools_page.py | adds the export of the rows that the page shows | `GET /tools.csv` |

## §14 Seams

| Seam | Existing contract | Planned change | Impacted flows | Verdict |
|------|-------------------|----------------|----------------|---------|
| app/tools_page.py `tools_page` | the rows of the page | none: the export reads the same rows | none | fits |

Integrations: None (searched: the whole repository).
