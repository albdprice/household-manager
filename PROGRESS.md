# Implementation log

Work through [the roadmap](ROADMAP.md) in order. Each entry below records the checks performed and any remaining limitations. Keep private verification dates, household results and operational notes in the installation.

## 2.1 · Portable foundation

- Separated shared code from household-specific rules, configuration and live files. The Git index has a default-deny file list, a local hook and a continuous integration workflow.
- A fresh installation starts empty apart from its settings row. The optional demonstration spans 90 days, with fictional activity and intentional gaps. Both installations rendered all pages locally.
- Schema version 2 indexes cash dates and training dates. A version 1 fixture upgraded once, retained a verified pre-upgrade copy and reopened without another migration. A simulated newer version was refused without changing its contents.
- Ran the editor, export, intake and privacy regression suite against isolated fictional inputs. Restored a fictional weekly archive into a temporary folder and compared the kitchen components with the originals.
- Outstanding recovery work includes an encrypted off-device restore drill. A local structural check alone cannot verify that a second device is recoverable.

## Next work

Build the Today coverage review and account cash charts. Reuse the same signed amounts and linked receipt identifiers as the ledger. Test incomplete days, excluded credits, intraday lows, stale balances and missing links.
