# Implementation log

Work through [the roadmap](ROADMAP.md) in order. Each entry below records the checks performed and any remaining limitations. Keep private verification dates, household results and operational notes in the installation.

## 2.1 · Portable foundation

- Separated shared code from household-specific rules, configuration and live files. The Git index has a default-deny file list, a local hook and a continuous integration workflow.
- A fresh installation starts empty apart from its settings row. The optional demonstration spans 90 days, with fictional activity and intentional gaps. Both installations rendered all pages locally.
- Schema version 2 indexes cash dates and training dates. A version 1 fixture upgraded once, retained a verified pre-upgrade copy and reopened without another migration. A simulated newer version was refused without changing its contents.
- Ran the editor, export, intake and privacy regression suite against isolated fictional inputs. Restored a fictional weekly archive into a temporary folder and compared the kitchen components with the originals.
- Outstanding recovery work includes an encrypted off-device restore drill. A local structural check alone cannot verify that a second device is recoverable.

## 2.2 · Today and cash review

- Added coverage for seven full days, including complete and partial diaries, blank days and weigh-in counts. Read-only checks separate duplicate or missing links and split discrepancies from statement reviews. A balance more than seven days old prompts review.
- Added 30, 60 and 90-day Cash calendar shortcuts. Each account uses signed integer-cent movements in the same order as its table. The plotted low starts today after earlier reservations, includes intraday changes and ignores planned credits. The offline snapshot shows 90 days.
- Tested the SVG, a transfer with an unconfirmed receiving side, planned pay, receipt splits, missing records, stale balances and read-only behaviour. Also checked that a forced database path fails the commit check.

## Weight trends

- Today, Daily check-in, Training and the weekly scorecard read the same weight history. Daily entries take precedence over completed training entries. Planned sessions contribute no readings.
- Added a 28-day rolling average to the existing daily points, 7-day trend, 90-day view and tabular equivalents. Each window requires two observed days. A day without a reading breaks the chart line. There is no calorie target or automatic exercise adjustment.
- Checked missing dates, two measurements, same-day precedence, chart markup and Training display using generated examples.

## One source checkout

- The read-only installation check compares shared source and launchers to a clean checkout, then compares the checkout to its last fetched upstream. Separate settings and private extensions stay local.
- Verified unchanged installations, a changed module, a deleted module and a redirected path. A failed comparison leaves the installation untouched.

## Next work

Build the spending calendar, then reconcile category variance and income allocation charts to the ledger. Check refunds, transfers and partial periods before adding scenarios. Keep the independent off-device drill open until a second copy has been restored.
