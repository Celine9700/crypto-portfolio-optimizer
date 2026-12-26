# Can planning ahead keep crypto funding income without trading it away?

**It avoided a lot of trading, but I couldn't show that it beat a much simpler rule.** And it earned less than 4% a year on idle dollars would have.

I buy a coin and sell the same quantity in perpetual futures, so price moves mostly cancel. Every few hours, one side of the futures contract pays the other. That payment is called funding, and it's usually the seller who receives it. In an [earlier project](https://github.com/Celine9700/crypto-portfolio-rebalancing), chasing the coins with the highest funding lost money because of trading costs.

This time I built an optimizer that plans up to two weeks ahead and counts the cost of every trade before making it. I chose all its settings on July 2022 to March 2026, wrote them in [protocol.json](protocol.json), and only then ran it on April to November 2026. That's 243 days. One basis point (bp) is $1 per $10,000 of the account.

| Optimizer minus | Net difference, bp a day | 95% interval | Adjusted p-value |
|---|---:|---:|---:|
| The same optimizer with costs ignored | +2.91 | 2.25 to 3.60 | 0.0001 |
| A simple switching rule | +0.29 | −0.12 to 0.78 | 0.22 |
| Cash earning nothing | +0.64 | 0.35 to 0.91 | 0.0002 |

Beating the version that ignores costs is close to certain by design, since both pay the same costs. The simple rule is the harder opponent, and there the interval includes zero. My own decision rule was to use the optimizer only if it clearly beat both the simple rule and cash. It didn't.

## What each strategy earned

Each account starts with $1 million and keeps at least 25% in cash as collateral when it trades.

| Strategy, test period | Net, bp a day | Funding | Costs | Traded per day | Average invested | Worst 5% of days | Largest fall |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cash | 0.00 | 0.00 | 0.00 | 0.0% | 0% | 0.0 | 0.00% |
| **Multi-step optimizer** | 0.64 | 0.89 | −0.25 | 3.5% | 62% | −3.4 | 0.18% |
| One-step optimizer | 0.63 | 0.90 | −0.29 | 4.0% | 62% | −3.6 | 0.18% |
| Simple switching rule | 0.36 | 0.88 | −0.69 | 2.8% | 48% | −12.4 | 0.44% |
| Multi-step, changing forecast | 0.29 | 0.51 | −0.22 | 2.2% | 37% | −3.7 | 0.19% |
| Switching rule with ridge forecast | 0.06 | 0.38 | −0.52 | 1.2% | 16% | −12.2 | 0.41% |
| Equal weight | −2.19 | −0.62 | −1.41 | 10.1% | 75% | −19.0 | 5.19% |
| Multi-step, costs ignored | −2.27 | 1.00 | −3.40 | 24.2% | 75% | −17.3 | 5.37% |
| Top two by funding | −42.90 | 1.62 | −45.22 | 202.6% | 75% | −150.9 | 64.87% |

"Traded per day" counts both legs as a share of the account. "Costs" includes the extra charge for coins that stop trading. What's left between funding, costs and net is the change in the gap between spot and futures prices.

![Value traded against net return](figures/turnover.png)

- **The optimizer made $15,737 on $1 million.** The simple rule made $8,699. Ignoring costs lost $53,727.
- **4% a year would be 1.10 bp a day.** The optimizer made 0.64. In the development years it made 1.57, when funding was higher.
- **Planning several steps added nothing I could measure.** The version that looks only one step ahead was 0.02 bp behind. The best forecast on development was the average funding of the last 30 days, which is the same for every future day, so there was little to plan around.
- **My ridge forecasts had smaller errors but made less money.** I predicted returns from funding, the price gap, volatility and trading volume. Those forecasts moved around more, so on development they caused more trading for the same planning horizon.
- **Size is where the optimizer may help.** At $10 million it made 0.38 bp a day and the simple rule lost 0.86. The optimizer spreads out its orders and invests less. At $100 million it was only 25% invested and made 0.15. I didn't test these differences formally.

## A switch the simple rule refused

On July 23, 2026 the rule held NEAR and looked at Zcash. Zcash was expected to earn 4.7 bp more over 14 days. Switching means four trades, which cost 20 bp before any market impact, so it stayed put. Over those 14 days NEAR earned 23.6 bp and Zcash 22.7. Switching would have lost about 21 bp of the position. The daily rows are in [the test report](reports/test-delisting-fix.json) under `rejected_switch`.

## One bug found after the test

TON's futures stopped trading in June 2026. My code charged market impact using that day's futures volume, which was zero, so it hit a floor and charged a huge cost. I fixed it to use the last day with trading and ran everything again. **None of the three comparisons above changed.** Four other strategies did:

| Strategy | First run | After the fix |
|---|---:|---:|
| Equal weight | −2.28 | −2.19 |
| Top two by funding | −44.68 | −42.90 |
| Switching rule with ridge forecast | −0.60 | +0.06 |
| Optimizer with changing forecast | −0.17 | +0.29 |

Both runs are saved: [first](reports/test.json) and [after the fix](reports/test-delisting-fix.json). The strategy table and the test half of the figure use the second.

## How I checked it

A C++ program keeps the books in whole numbers, so nothing is rounded. It stops if the change in the account differs from spot plus futures plus funding minus costs. A separate Python version does the same sums another way. They matched on all 76,277 records of the optimizer's test run, to the last unit. Other checks change future prices and confirm that past decisions stay the same, and solve small portfolios by brute force. Mistakes I found are in [review.md](review.md), and the longer write-up is in [note.md](note.md).

## Run it

You need Python 3.13, CMake, Ninja and a C++20 compiler. The tests are offline.

~~~powershell
python -m pip install -r requirements.txt
cmake -S . -B build -G Ninja
cmake --build build
python -m pytest -q
~~~

The full study downloads about 60,000 small public files and needs no account. Allow a few hours.

~~~powershell
python fetch.py daily
python universe.py
python fetch.py hourly
python develop.py
python open_test.py delisting-fix
python figures.py
~~~

`open_test.py` won't overwrite a saved report. Delete or move that file first if you want to repeat the run.

## Limits

- Trading costs are assumptions: 5 bp spot fee, 3 bp futures fee, 1 bp for half the spread on each leg, plus market impact. I had no order book data. At ordinary retail fees the optimizer made 0.36 bp a day.
- Prices are the first trade of an hour. Both legs are assumed to fill at the same time.
- Eight months is short. I expected to detect a difference from the simple rule of about 0.4 bp a day, but the test was noisier than development and could only pick up about 0.65.
- The optimizer uses the same cost formula that charges it, with older volume. Real costs would be less predictable.
- Collateral checks use hourly prices and an assumed 5% margin rule. They're scenarios and can't rule out a forced sale.
- One exchange, with dollars held as USDT. I don't model the exchange failing or USDT losing its peg.
- Before the test I accidentally saw three days of November 2026 bitcoin prices while checking a file format. No result was visible.

## License

Copyright 2026 Celine Sana. The [Apache License 2.0](LICENSE) covers the original source code, tests and build scripts, subject to the exclusions below. See [NOTICE](NOTICE) for attribution.

The Apache license excludes the research optimizer in `optimize.py`, documentation, reports, figures, data and third-party material. Third-party materials remain subject to their own terms.

Celine Sana
