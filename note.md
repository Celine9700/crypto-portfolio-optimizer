# Research note: planning trades in a crypto funding portfolio

## Question

A portfolio that is long a coin and short its perpetual future earns funding with little exposure to price. Funding moves around, so the best coins change. Can an optimizer that plans several days ahead, and knows what trading costs, keep that income? Does it beat rules that fit in a sentence?

## Data

Everything comes from Binance's public archive. I used hourly spot, futures and mark prices, plus every funding payment at its actual time. Each file was checked against its published SHA-256 hash.

I started from every dollar perpetual in the archive that also had a spot market, including those no longer listed. That gave 480 pairs. Each day I kept the 20 with the highest trading volume over the previous 30 days, measured on the thinner of the two markets. Both markets needed 90 days of history. In all, 123 coins qualified at some point from 2022 to November 2026, and 44 during the test. Dollar and gold tokens were left out. Contracts covering 1,000 coins were matched to 1,000 coins of spot. A coin that changed its name counts as a delisting followed by a new listing.

| Period | Dates | Use |
|---|---|---|
| Warm-up | January to June 2022 | Trains the first forecasts |
| Development | July 1, 2022 to March 30, 2026, 1,369 days | Every choice |
| Test | April 1 to November 29, 2026, 243 days | Opened after the protocol was committed |

## Method

**Clock.** The decision uses data up to midnight UTC. Trades fill at the first price after 01:00. Funding paid at 01:00 goes to whoever held the position before the trade.

**Forecasts.** The simple forecast is average funding over the past 1 to 30 days. The other is a ridge regression on funding, the futures premium, volatility and volume, refitted every 30 days on completed outcomes only. I also tried the average of the two.

**Risk.** I estimated how hedged returns move together from the past 60 days with Ledoit-Wolf shrinkage. On development it gave a slightly steadier low-risk mix than exponentially weighted averages, 3.35 bp a day against 3.47. Both understated risk badly. Squared returns averaged about four times the predicted variance.

**Optimizer.** It chooses holdings for five future dates that together cover 14 days. It adds up expected income, then subtracts a risk charge, fees, half the spread and market impact. It makes only the first trade and solves again the next day. No coin may exceed 15% of the account, the total can't exceed 75%, and at most 50% of the account can move in a day.

**The simple rule.** It has five slots of 15% each. It switches when the expected gain over 14 days beats the fees and spreads on all four trades. Its settings came from 18 combinations. The multi-step optimizer had 18 too.

**Costs.** Everyone pays 5 bp in spot fees, 3 bp in futures fees and 1 bp of half-spread on each leg. Impact is half of daily volatility times the square root of order size over that day's volume.

**Statistics.** I compared daily net returns on the same dates, using a bootstrap that keeps blocks of 10 days together. P-values are Holm-adjusted for three comparisons. I called 0.5 bp a day a useful improvement.

## Results

| Multi-step optimizer minus | Development | Test | Test 95% interval | Adjusted p |
|---|---:|---:|---:|---:|
| Costs ignored | +2.29 | +2.91 | 2.25 to 3.60 | 0.0001 |
| Simple switching rule | +0.05 | +0.29 | −0.12 to 0.78 | 0.22 |
| Cash | +1.57 | +0.64 | 0.35 to 0.91 | 0.0002 |

All figures are bp of the account per day. Blocks of 5 or 20 days give the same reading.

**The cost term did its job.** The optimizer collected 0.89 bp of funding a day and paid 0.25 in costs. With costs ignored it collected 1.00 and paid 3.40.

**It wasn't just sitting in cash.** It was 62% invested on average, against 48% for the simple rule. Per dollar invested it earned 1.04 bp a day against 0.75.

**The steps added very little.** With a 30-day average as the forecast, every future day looks the same. The one-step version reached almost the same holdings and finished 0.02 bp behind, with an interval of −0.01 to 0.04. A plan with changing forecasts earned 0.29 after the delisting fix.

**A cap on tail losses changed little.** On development I limited the average loss on the worst 5% of the past 90 days to 3 bp. Net return went from 1.57 to 1.51 and the worst 5% of days improved from −4.1 to −3.5.

### Different costs and sizes

| Test, bp a day | Optimizer | Simple rule | Costs ignored |
|---|---:|---:|---:|
| Base case | 0.64 | 0.36 | −2.27 |
| 1 bp per trade, as in my earlier study | 1.10 | 1.10 | 0.89 |
| Ordinary retail fees | 0.36 | −0.02 | −3.11 |
| Double impact | 0.49 | −0.19 | −4.41 |
| $10 million | 0.38 | −0.86 | −6.82 |
| $50 million | 0.22 | −2.97 | −14.45 |
| $100 million | 0.15 | −4.59 | −19.74 |

The gap over the simple rule comes from market impact. With 1 bp trades and no impact there is none. The simple rule buys a full slot at once, while the optimizer can build a position over several days. A rule that split its orders might close much of that gap. I didn't test one.

### Collateral scenarios

With 5% or 10% required margin, the optimizer never ran short during the test. At 20% it ran short on one day and needed $14,248. If no cash could be moved to the futures account for a week, 3% of starting days ended in a shortfall, at most 4.7% of the account. Filling the futures leg an hour late changed the average by 0.02 bp a day, and the worst day by 8 bp. These use hourly highs with every coin peaking together.

## What could be wrong

- Spreads and impact are assumed. The ranking against the simple rule depends on impact.
- The optimizer knows the shape of the cost formula, which helps it.
- The best settings sit at the edge of what I tried. The 30-day average was the longest I allowed.
- I added two things after seeing early development results: a 30-day option for the simple rule, and the blended forecast. The first made the simple rule much stronger.
- The test was noisier than development. It could detect a gap of about 0.65 bp from the simple rule, not the 0.39 I had planned on.
- Forced sales wait two days and pay an extra 50 bp per leg. Real delistings are announced, so a trader could leave earlier.
- The archive has no mark prices for one coin from October 2025 to September 2026. It was eligible on 29 test days. I used its futures prices for the collateral check and funding.

## Decision

**I wouldn't use the multi-step optimizer at $1 million.** It failed the rule I wrote beforehand, because it didn't clearly beat the simple rule. It also earned less than 4% a year on idle dollars, which comes to 1.10 bp a day. Counting trading costs matters a great deal. Planning several steps ahead didn't, at least with these forecasts. The next thing worth testing is a simple rule that splits large orders, at $10 million, on new dates and with measured order book costs.

Celine Sana
