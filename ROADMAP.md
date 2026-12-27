# Household Manager roadmap

A local household manager for daily decisions, from choosing dinner to checking cash before a bill. It should work on an ordinary laptop with no subscription, wearable or assistant. An assistant can use the same records and validations as the household.

This is the work order. A checked box means the implementation and its local checks are complete. A scheduled item or suggestion is never proof of completion. See [the implementation log](PROGRESS.md) for validation, deferred work and the next task.

## 2.1 · Private records and reusable software

1. [x] Create an independent local Git history from reviewed source. Keep runtime folders, generated reports, mail, backups, credentials, personal prompts and previous versions outside it. Refuse unreviewed additions.
2. [x] Move personal defaults, seed records, payroll, account names, local deadlines, menus and household-specific exceptions outside shared code. Use explicit configuration for dates, goals and optional weather. Preserve existing installations.
3. [x] Start with a blank household. Offer an optional, wholly fictional 90-day demo. Require a new destination and protect existing data. Never seed personal examples on first run.
4. [x] Record database versions, refuse newer schemas, back up before upgrading, run changes in order and verify a second run changes nothing. Test old schemas using synthetic fixtures.
5. [x] Test blank setup, demo, editor, exports, privacy and restoration locally on sample data. Configure continuous integration for clean checkouts. Never send a live household to CI.
6. [x] Test recovery into a separate directory. Check SQLite integrity and the corresponding kitchen files together. Record when a real local restore was last verified.
7. [ ] Test encrypted off-device recovery under the owner’s control.

**Exit check** — A new operator can run the source without the original owner's files. A clean install has no balances, goals inferred from personal history, appointments, purchases, workouts or meal history. The active installation still opens and existing records reconcile.

## 2.2 · Today and financial visibility

1. [x] Put a short list of actionable items, current weather if enabled, quick entries and important coverage gaps before detailed charts. Distinguish blank, estimated, planned, logged and reconciled. Let people drill down to the source.
2. [x] Add 30, 60 and 90-day projected cash charts by account. Show the minimum, its date, reserve floor, planned debits and excluded unconfirmed credits. Keep any hypothetical income in a separate scenario.
3. [x] Add an independent, read-only check for duplicate receipt links, orphaned records, unreconciled claims, stale balances and incomplete days. Separate findings from items requiring human judgement.
4. [ ] Build a spending calendar heatmap, monthly budget variance waterfall and a flow diagram showing where income goes. Reconcile every view to the signed ledger. Exclude internal transfers, duplicate repayments and estimates. Keep incomplete periods visible.
5. [ ] Extend debt reduction, net worth and subscription views with history, annual equivalents, renewal dates and an income-gap simulator. Explain differences in date coverage.
6. [ ] Add saved filters, global search across records, compact mobile forms, keyboard navigation, accessible chart tables and configurable modules. Test at 320, 390, 768 and 1440 px on real browsers.

**Exit check** — From Today, a person can answer what needs attention, when cash will be lowest and which entries explain the result.

## 2.3 · Health and athletic performance

1. [ ] Use a single daily weight series across Today, Training, check-in and the weekly review. Plot daily measurements, trailing 7-day and 28-day averages, and a longer view. Never fill missing observations with zeros.
2. [ ] Add optional body mass to Apple Health and supported CSV imports. Normalize units, preserve the measurement source and timestamp, preview conflicting readings, prevent replay and retain confirmed manual values.
3. [ ] Compare planned and completed swim, ride, run and strength minutes by week. Show sleep, resting heart rate, HRV by source and method, hydration, steps, protein per kg and fibre. Show observation counts and diary coverage.
4. [ ] Offer optional waist measurements, energy, mood and soreness. Allow two aligned charts with their own axes, units and gaps. Explain that associations are exploratory.
5. [ ] Leave calorie targets disabled. Revisit only after sufficient complete intake and activity records and an explicit user decision. Avoid double-counting wearable energy estimates.

**Exit check** — A second import is safe, measurement provenance is visible, and incomplete diaries never bias food averages.

## 2.4 · Kitchen, grocery and meal planning

1. [ ] Link the recipe notebook to an editable weekly calendar. Scale portions independently of a recipe, mark meals away and leftovers, and keep the default one lunch and one dinner batch configurable.
2. [ ] Rank candidate batches by verified stock, approaching package dates, preparation time, dietary restrictions, feedback and price. Show missing labels and uncertain substitutions. Require approval before changing the forecast.
3. [ ] Preview the grocery list with pack rounding, current portions, a grocery ceiling, missing items and alternatives. Avoid treating a cart as a delivery. Require receipt confirmation and one linked payment.
4. [ ] Show cost per portion, per 100 g protein and per 1,000 kcal when supported. Track comparable unit prices, pack changes, waste in units and dollars, fridge and freezer coverage, and days to restock. Label any savings estimate with its comparison.
5. [ ] Record cooking once. Eating a portion must never consume raw ingredients again. Add a week-end report on leftovers, actual preparation time, ratings and meals worth repeating.

**Exit check** — A selected batch can be traced through forecast, shop, receipt, preparation, portions, intake and waste without double entry.

## 2.5 · Home, possessions and administration

1. [ ] Connect possessions to purchases, locations, manuals, warranties, service intervals and odometers. Add optional local item labels and search.
2. [ ] Calculate replacement reserves from expected replacement cost and date. Combine annual renewals, equipment, travel, gifts and irregular expenses in a funding calendar. Separate allocations from spending.
3. [ ] Expand the document register for renewals, insurance, tax dates, appointments and contracts. Store discreet references and dates. Keep originals private.
4. [ ] Extend cleaning schedules, consumable estimates and move checklists. Respect temporary accommodation, travel, recovery and pantry holds. Confirm completion explicitly.

**Exit check** — A renewal, service or purchase has one owner, one due date and one financial treatment.

## 2.6 · Career and transitions

1. [ ] Connect applications, contacts, next actions, interviews, deadlines and outcomes. Show a stage funnel with counts and next follow-up dates. Separate leads, submissions and offers.
2. [ ] Add research, writing and professional development milestones with planned and completed study hours.
3. [ ] Compare compensation, equity and location scenarios, moving costs, signing dates, income gaps and runway. Keep unsigned income out of available cash.

**Exit check** — A scenario can be explored and discarded without modifying actual records or commitments.

## 3.0 · Distribution

1. [ ] Add a first-run wizard for region, currency, time zone, household size, modules, stores and review cadence. Document a manual workflow and optional assistant adapters.
2. [ ] Ship documented upgrades, versioned exports, rollback instructions, user and contributor guides, accessibility checks, a tested demo and a fresh-install walkthrough.
3. [ ] Run a final independent review of all files, Git history, author metadata, logs, examples, screenshots, dependency licences and outbound connections. Pick a licence with the owner.
4. [ ] After owner approval, publish the clean repository and enable GitHub's template option. Keep personal history and all runtime data outside it.

**Exit check** — A second household can install, customize, back up, update, restore and remove the application without access to the first household.

## How to divide the work

These are suggested conversation boundaries. The software remains usable with no agents. Start a specialist conversation only when the work warrants it. Read from the same household, assign one writer to each change, and verify the result before reporting completion.

| Role | Owns | Handoff |
| --- | --- | --- |
| Coordinator | Daily briefing, calendar conflicts and check-ins | Route only changes and exceptions |
| Finance and wealth | Accounts, cash, debt, budgets and reconciliation | Link a purchase once |
| Kitchen and nutrition | Recipes, grocery receipts, stock and prepared portions | Report actual ingredients and missing labels |
| Health and training | Weight, recovery, training and imports | Preserve units, source and date |
| Home and maintenance | Chores, equipment, warranties and documents | Confirm completion before recording |
| Career and administration | Leads, applications, deadlines, development | Share only confirmed timing and next action |
| Moving and accommodation | Temporary logistics and scenarios | Retire the workspace when settled |
| Independent reviewer | Read-only anomaly detection and verification | Return evidence and uncertainty, never repair automatically |
| Software maintainer | Source, tests, release checks and recovery | Use fictional fixtures and keep live data private |

## Review cadence

| When | Output |
| --- | --- |
| Morning | Three priorities, conflicts, preparation, weather and previous-day coverage |
| Evening | Check missing entries, meals, activity, expenses and tomorrow |
| Before weekly planning | Review the same spending cutoff, upcoming costs, training, travel, shortages and portions |
| Batch day | Confirm actual ingredients, portions and storage |
| Payday | Confirm the deposit, then review reserves and low points by account |
| Monthly | Reconcile each ledger, review category changes, claims, debt and net worth |
| Quarterly | Check subscriptions, equipment, document dates, backup recovery and changing priorities |
| Annually | Household report, recurring expenses, next year's funding and retention review |

Prefer one short exception list over repetitive notifications. Match existing calendars, reminders and completed occurrences. Avoid adding duplicate automations. Never submit payments, messages, orders, applications or calendar changes from a suggestion.

## Design references

- [Actual Budget](https://actualbudget.org/docs/reports/) for customizable financial reports and [balance forecasts](https://actualbudget.org/docs/experimental/balance-forecast-report/).
- [Grocy](https://grocy.info/) for inventory-aware planning and [Mealie](https://docs.mealie.io/documentation/getting-started/features/) for adjustable servings and meal calendars.
- [Intervals.icu](https://forum.intervals.icu/t/activities-page-a-guide-to-getting-started/17698) for wellness and activity comparisons.
- [HomeBox](https://github.com/sysadminsmedia/homebox) for possessions and warranties, and [Paperless-ngx](https://docs.paperless-ngx.com/usage/) for review queues and history.
- [SQLite backups](https://www.sqlite.org/backup.html) and [GitHub templates](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-repository-from-a-template) for release and recovery design.

These references are design examples. The project does not require accounts with them.
