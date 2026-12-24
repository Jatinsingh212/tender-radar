# REL-16: two wordings the relevance scorer misreads (draft for sign-off)

**Status: adopted on 2026-12-24.** The owner relayed the manager's approval the same day ("manager approved, apply
the patch and deploy"). The patch below is now part of `tender_dashboard/relevance_v2.py` as rule R10, and
`tests/test_rel16.py` pins it. The rest of this page is the proposal as it was signed off; where it says "draft" or
"would", read it as the state before adoption. `relevance_v2_draft.py` was removed on adoption (it was the scorer
with the patch applied, which is now the scorer itself).

Prepared on 2026-12-24 at the owner's request ("Draft both word changes with a before-and-after alert list; deploy
nothing").

## The problem

One tender in the Maharashtra portal's public list of 2026-12-24 is a purchase of goods and still passes the alert
rule (policy P5, score 25 or more):

> Supply, Installation and Commissioning of Desktop Computers, Multi-Function Printers, Sheet-Fed Scanners and UPS
> For PMC Schools in Prabhag No.37 B

It scores 25 for two reasons:

1. **The goods wording is not recognised.** The scorer knows "supply of", "supply and installation" and "supply
   installation". A comma between the words ("Supply, Installation and ...") matches none of them.
2. **"PMC" is read as project-management consultancy.** Here it is Pune Municipal Corporation.

State portals use both wordings all the time, and they are new to the app (the state readers start with the cloud
run of 2026-12-24), so more such rows are to be expected.

## The two changes

Both are in `relevance_v2.patch` (21 lines added, 3 comment lines replaced). `relevance_v2_draft.py` is the scorer
with the patch applied, kept here only so that the two can be compared.

**1. Goods wording.** "supply" or "supplying", followed by one of *delivery, installation, erection, fixing, fitting,
laying, testing, commissioning*, counts as a goods wording whatever joins the two: a comma, "&", "and" or nothing.
It is then treated like the goods words already in the list: the score is capped at 10, or reduced by 10 when the
title itself has consultancy wording. It does **not** apply after *water, power, gas, energy, electricity*, because
"water supply and ..." names a sector, not a purchase.

**2. "PMC" as a municipal corporation.** "PMC" earns no points when it stands next to a municipal word:
- "Municipal Corporation (PMC)";
- "PMC" followed by *school(s), hospital(s), dispensary, ward(s), prabhag, zone(s), area(s), limit(s), jurisdiction,
  garden(s), property, election(s), employees, main building, premises*.

Everywhere else "PMC" scores as before ("Appointment of PMC for ...", "Project Management Consultant (PMC)").

## Before and after

Scored with both versions by `tools/relevance_compare.py`. The full lists are in `compare_2026-12-24.md` (and
`.json`).

| Data | Tenders | Alerting before | Alerting after | Would stop | Would start |
|---|---|---|---|---|---|
| Seed database of 2026-11-26 (all sources) | 5,137 | 529 | 529 | 0 | 0 |
| CPPP public lists of 2026-12-24 | 325 | 4 | 4 | 0 | 0 |
| Maharashtra public list of 2026-12-24 | 10 | 1 | 0 | 1 | 0 |
| Labelled test set | 90 | 35 | 35 | 0 | 0 |

"Alerting" means the tender passes policy P5; an alert is only ever sent while a tender is open.

**Would stop alerting: 1.** The Maharashtra tender quoted above (score 25 → 0).

**Would start alerting: 0.**

**Scores that change without changing any alert: 2.** Both go from 15 to 10 and were below 25 already:
- EXIM Bank: "Corrigendum 1: Request for Proposal for Supply, Installation, and Commissioning of NetApp Storage ...";
- CPPP: "Notice Inviting Expression of Interest (EoI) for Selection of System Integrator or Backend Partner for
  Supply, Installation, Testing and Commissioning ...".

**Labelled test set (83 labelled rows, AI-labelled until the manager's own labels, decision D12).** Unchanged:
precision 0.906, recall 1.0 before and after. Every score and theme is the same; one goods row's explanation gains
the new label.

### How typical wordings would score

These are made-up examples, not tenders from any portal. They show the edges of the two rules
(`tests/test_rel16.py` pins each one).

| Wording | Before | After | |
|---|---|---|---|
| Desktop Computers and UPS for PMC Schools in Prabhag No.37 B | 25 | 0 | stops |
| Annual rate contract for Pune Municipal Corporation (PMC) | 25 | 0 | stops |
| Design, Supply, Installation, Testing & Commissioning of solar plant; study of output | 25 | 15 | stops |
| Appointment of PMC for Smart City projects | 25 | 25 | kept |
| Selection of Project Management Consultant (PMC) for water supply scheme | 80 | 80 | kept |
| Providing consultancy for road safety audit within PMC limits | 80 | 55 | kept, lower |
| Consultancy services for design, supply, installation supervision of SCADA | 55 | 45 | kept, lower |
| Feasibility study for water supply and delivery systems in 12 towns | 25 | 25 | kept |
| **Feasibility study for supply and delivery of piped gas** | 25 | 15 | **the cost: a study worded like a purchase is lost** |

The last row is the known cost. The existing goods words have the same effect today ("Feasibility study for supply
of ..." also loses 10 points), so the draft adds no new kind of loss, only more wordings that trigger it.

## What this evidence does not show

- **Production data was not read.** It needs the sign-in. The newest full data set available offline is the seed
  database of 2026-11-26; the PC's database was left alone because its lock files are present.
- **There are almost no state-portal tenders in the data**, and they are where these wordings matter. Ten rows from
  one portal is the whole sample. The real size of the effect will show once the state readers have run for a few
  days.
- **No new blind test set was drawn.** The labelled set is the existing one, and it contains no "PMC" row of the
  municipal kind and no affected goods wording that scores 25 or more. The manager's review of a "would stop" list
  from production data is the check that is still missing.

To repeat the comparison on production data: download a daily backup from the Blob store (DEPLOYMENT_GUIDE,
section 6, steps 1 to 3), then

```powershell
python -B -I tools/relevance_compare.py --before engineering/baseline-2026-11-28/relevance/revised_scorer_frozen_v2.py --draft tender_dashboard/relevance_v2.py --db "path\to\copy.db=Production" --policy-draft --date 2027-01-05 --out engineering/rel16/compare_production
```

The tool only reads. It refuses the app's own database and any database file that is in use.

## Not included

The alert policy keeps a short goods list of its own for World Bank consultancy and UNDP RFP notices, which pass
whatever their score. That list has the same comma gap. No tender in the data above is affected (the report's
section "Changed by the policy half alone" is empty), so it is left out of the patch. If wanted, it is two lines in
`tenders.policy_eligible`; `--policy-draft` already shows its effect.

## To adopt after sign-off

Done on 2026-12-24 (see the implementation log). The comparison can be repeated at any time with the scorer frozen
before the rule as "before":

```powershell
python -B -I tools/relevance_compare.py --before engineering/baseline-2026-11-28/relevance/revised_scorer_frozen_v2.py --draft tender_dashboard/relevance_v2.py --fixtures --labelled tests/fixtures/relevance/holdout_ai_labelled.jsonl --policy-draft --out engineering/rel16/compare_again
```

The steps as proposed:

1. `git apply engineering/rel16/relevance_v2.patch`
2. In `tests/test_phase9.py::test_port_equals_the_frozen_scorer`, compare score and themes instead of the whole
   breakdown (one goods row's explanation gains the new label; its score stays 0).
3. In `tests/test_rel16_draft.py`, delete `test_the_draft_is_not_in_force` and point the remaining tests at
   `relevance_v2`; delete `relevance_v2_draft.py`.
4. `python -B -m pytest`, commit, deploy Vercel. The next refresh re-scores the stored tenders by itself (the rules
   changed), in slices on the cloud.
5. Record the sign-off in the register (REL-16) and the implementation log.

To undo: `git revert` the commit and redeploy; the next refresh scores everything back.
