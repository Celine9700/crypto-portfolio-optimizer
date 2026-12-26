# What I found when I checked my own work

These are the mistakes that my checks turned up. The first three were fixed before the test period was opened. I found the last one in the test results.

| What was wrong | How I noticed | Fix | Test that guards it |
|---|---|---|---|
| Some of Binance's monthly perpetual files have no rows for February 26 to 28 and April 1 to 2, 2022. My table read that as "the perpetual did not trade", so one leg kept an old price while the other moved. It showed hedged gains and losses of 3% to 11% a day that never happened. | I listed every hedged return above 3% in a day and saw the same few dates across many coins. | Fetch gaps of up to five days from the archive's daily files. | `test_days_missing_from_a_monthly_file_come_from_daily_files` |
| My simple switching rule had no limit on its total position. After a rally, five holdings could grow past 75% of the account and eat into the cash kept as collateral. The optimizer was not allowed to do that, so the comparison was uneven. | The collateral check reported missing cash for the simple rule on days when the optimizer had none. | Trim back to 75% once the total passes 80%. All settings for the rule were chosen again. | `test_switch_rule_restores_the_collateral_reserve_after_a_rally` |
| Stopping the downloader could leave half a file that a later run would treat as finished. | I stopped a run and then had to check every file by hand. | Write under a temporary name and rename at the end. | None. I checked that every file opens. |
| When a coin stopped trading, the forced sale was charged market impact using a day with no volume. The formula fell back to a tiny floor and charged several percent. In the test this hit four strategies that held TON in June 2026. | Two strategies had one very bad day on the date of a forced sale, with a cost far above the 0.5% penalty I had written down. | Use the last day on which both markets traded. The whole test was run again and both reports are kept. The three main comparisons did not change. | `test_a_delisted_coin_is_closed_at_its_last_price_with_a_penalty`, which fails on the old code |

The first problem was only in the months used to warm up the forecasts, before the simulated trading starts.
It still mattered, because the forecasts learn from those months.
