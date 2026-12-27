# Household Manager

Run a household from one local folder. Today brings together check-ins, urgent dates, shopping, spending and training. The ledger, pantry, diary, reports and backups stay in your private installation.

## Try it

Use Python 3.12 or newer on macOS or Linux with the system time zone database. Run these commands from this source folder. No package installation is required.

```sh
python3 setup_household.py "$HOME/Household Demo" --demo
cd "$HOME/Household Demo"
python3 household.py
```

The demo contains fictional activity across 90 calendar days. Missing measurements stay blank. Stop the local server with Control-C. On macOS you can also open Start.command in the new folder.

## Start your own household

Return to the source folder. Choose a new location outside any Git checkout. Keep personal files away from shared folders.

```sh
python3 setup_household.py "$HOME/My Household" --timezone America/Toronto
cd "$HOME/My Household"
python3 household.py
```

1. Check Household mode, then enter a confirmed dated balance and floor per account under Money. Use the same short aliases everywhere. Enter CAD dollars in forms. Planned credits stay out of available cash.
2. Add pantry labels and actual counts. A cart is a plan. A confirmed delivery creates its expense once. Check the receipt links before adding separate spending.
3. Use Daily check-in for totals, including weight in kg. Mark nutrition complete when the full diary is available. Skipped days stay unknown. There is no calorie target.
4. Review shortfalls, overdue items and discrepancies. The app never makes a payment, submits a grocery order or confirms a workout on its own.

With the app stopped, edit the installation's `household_config.json` to set integer step or water goals, the primary account alias, pay dates or time zone. Leave unknown goals as null. Optional monthly planning entries use YYYY-MM keys and a four-item list of integer cents for income, debt payments, transfers and a deposit expense. Keep optional local Python and JavaScript extensions private and trusted.

Toronto weather is off by default. Pass `--toronto-weather` during setup to request city-level forecasts from [Open-Meteo](https://open-meteo.com/). Live mode caches the attempt by Toronto date. Account and health records are never needed for weather. Read-only exports can be rebuilt offline with `python3 household.py --snapshot`.

## Recovery and development

Stop the server before copying or upgrading a household. Save an independent copy first. The launcher creates local daily database copies, weekly archives and monthly finance exports on first use in the period. Keep an encrypted copy on a separate device. A local Git checkout holds only the software.

Run `python3 verify_restore.py .backups/week-YYYY-WW.tgz` in the installation with a trusted weekly archive from this version. It checks database integrity and required JSON structures in a disposable folder. For full recovery, restore the complete matching folder separately, check the last confirmed changes and then decide which installation to keep. Never mix records from different dates. Backups on the same disk cannot cover loss of that disk.

In this source checkout, enable the local commit check once and run the isolated suites.

```sh
git config core.hooksPath .githooks
python3 check_release.py
python3 test_household.py
python3 test_distribution.py
```

Use one source checkout for application development. Keep each installation outside that checkout. To compare an installed copy against a clean commit, run the following from the source checkout.

```sh
python3 check_release.py --installation "$HOME/My Household"
```

This command reads the shared software files and launcher permissions only. It reports local differences and compares the commit to the last fetched upstream branch when available. It does not fetch, overwrite changes or open household records.

The release check inspects the staged Git tree. Review changes manually as well. Only approve source files, portable launchers and fictional examples. Avoid pasting real records into code, test fixtures, screenshots or issue reports.

See [the roadmap](ROADMAP.md) and [the implementation log](PROGRESS.md).
