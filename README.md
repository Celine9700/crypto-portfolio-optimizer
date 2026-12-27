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

## Development history

The [original commits](https://github.com/Celine9700/crypto-portfolio-optimizer/commits/8fa2173a0c77828f14ecd62fc65e698372a26660) record the December 2026 study. The [step-by-step history](https://github.com/Celine9700/crypto-portfolio-optimizer/commits/806d2056ce5d1e990742c650017a699e2504cc57) reconstructs the portfolio ledger, optimizer and strategy comparisons from that work. The dates in this sequence are illustrative.

<details>
<summary>Browse all 52 changes by date</summary>

| Illustrative date | Change |
| --- | --- |
| [2023-08-09](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/912d5b9fb5da9c5c0309e8a286b029de928250e1) | Use 128-bit integers for the cash ledger |
| [2023-08-12](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/123460bd98a5517f82071792f4a42d1901742c2d) | Reconcile both legs of the hedge at each close |
| [2023-08-17](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/747f84f22ea7e8cecee536144d26e9eddff06b10) | Replay trades from a file and reject out-of-order events |
| [2023-08-22](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/97e9f0bb85fdeb17ff30d0cb438716efbae67b04) | Double-check the C++ ledger with Python's Decimal |
| [2023-08-23](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/a0e7018bbc891f906b5046897f9f31401d3df7db) | Check the margin shortfall when the mark jumps to $500 |
| [2023-08-25](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/7157b04fe2e8715359380409d56e6249deb9837e) | Test overselling and timestamps that run backwards |
| [2023-08-31](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/09863f2c7f1e55f85b62e566eb75632aab4ea598) | Keep the 1 a.m. fill out of the midnight decision |
| [2023-09-02](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/cdbe89b21d9177e2e5661c6b686e48b55ab02056) | Carry the last quote through missing bars, including trailing gaps |
| [2023-09-06](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/200d241973ac6ec2626309539de776967bcad0c3) | Reset listing age after more than a week without a trade |
| [2023-09-08](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/4a519d971e98432aad043fc04c701bac6b653775) | Rank coins by volume on the less liquid side of the hedge |
| [2023-09-14](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/5f9215b4e53f69d6a2a5af2a28ef8d870d01fbe7) | Generate hourly test prices with funding every eight hours |
| [2023-09-18](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/f1f9b7cc0e27002df4529bf8f7b49f6abdd3fc42) | Calculate funding, basis and volatility over several windows |
| [2023-09-22](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/cff6ec7f82551354f1e93f4d8623256a29001341) | Leave unfinished returns out of the monthly ridge fit |
| [2023-09-25](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/1814453aad753add43dfe8902638efe4c2220a78) | Set a volatility floor for coins that barely move |
| [2023-10-04](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/d84d78a80a92c52789a657c4035ca995818f7914) | Score a set of portfolio weights independently of the solver |
| [2023-10-10](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/f60e8c255eb82e72e850f66b2ad5cdda8c5335db) | Plan several trades at once with Clarabel |
| [2023-10-12](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/1bf65a13e7481cb996f940887c5fbd031a51a123) | Try every weight on a small grid to check the two-coin solution |
| [2023-10-16](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/4d55389e453856e60fc761d62810e66dcc5a72a8) | Compare the solver with SLSQP and solve one coin by hand |
| [2023-10-18](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/94d63077eaee57781e2da163be98ffc1fccb837d) | Give the optimizer a good reason to do nothing |
| [2023-10-25](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/5f4326df9ae5cae01e24662d3e807131f730004b) | Limit the average loss across the worst 5% of days |
| [2023-10-31](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/942fbaea6729f9ce5445529aaea341d32d7bca1a) | Round trades to whole lots and check the cash balance |
| [2023-11-03](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/702cc9fe9b43240ea3be197262e3315791b73820) | Switch coins only when the extra income covers both trades |
| [2023-11-08](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/c3e2df9bbdf0d72d9f6b64a162bdca0d894ac602) | Trade the first step of the plan and reoptimize tomorrow |
| [2023-11-10](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/d9f9e537fdc6e1403dc31206511b1424ad0dc434) | Compare the two ledgers at prices from $0.0001 to $90,000 |
| [2023-11-14](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/5daba68354ddd8e511c9eb64b418121a6571ef95) | Test the forced sale after two days without a trade |
| [2023-11-18](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/855ecf77f704621b771c893e002d0900e940bcf7) | Check that future data can't change today's target weights |
| [2023-11-21](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/a8d9d29705c0f8eb409d78ca070405427cfc7fbe) | Cover the 90-day listing cutoff and long gaps in trading |
| [2023-11-28](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/5131b9c0a0678979e79977e3803b4d39fec449b3) | Report daily returns, drawdowns and collateral shortfalls |
| [2023-12-02](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/e303513219a6a96cd8cd37fe49bb9f4ed33eb6e7) | Resample whole blocks of days when comparing strategies |
| [2024-07-12](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/bb8d028d22ce5405b60ca23c6491d7accbf4ea2d) | Follow the archive listing through the last page |
| [2024-07-14](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/0f45e1ca6f961957714eda463bb621ca63ff8fda) | Match 1000SHIB to SHIB and keep the contract size |
| [2024-07-16](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/7a2ceb33fa17e5c1a8cc2760303ec8a1d75856d0) | Verify each ZIP before reading the candles |
| [2024-07-19](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/1bfdf5287b46f0fb2bd41f9f70fdff5af730ba72) | Write Parquet files atomically and keep the original price strings |
| [2024-07-20](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/fd968dd8f3f29232d6485bb93bdc3d39f9016668) | Check that one extra byte trips the checksum |
| [2024-07-23](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/3086f93598081a3ddfcaa3835411ac0df9647bcd) | Fill gaps in monthly candles from the daily archives |
| [2024-07-26](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/ac4c3c9bdc62a22f09406a0b0974226a2373a647) | Put spot and perpetual volume on the same daily calendar |
| [2024-07-30](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/965088f5d5e359da068a83c4c6c82085cc231d01) | Save daily membership and a list of coins that ever qualified |
| [2024-08-02](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/bcbbf9811e3b7316ee6d536902cb38f0c9e56725) | Download hourly bars in parallel for qualifying coins only |
| [2024-08-07](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/05d59445aabbd37f634cb289d035ebffd172102d) | Round late funding timestamps to the nearest settlement hour |
| [2024-08-09](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/5bfebe6047b2d0b39fa33665902cd6f08cb264c5) | Build a 60-day test market with a 1,000-coin contract |
| [2024-08-12](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/78d84a5505334246e11cde002441d1feaa6d53b5) | Assemble daily signals, fills and returns from hourly bars |
| [2024-08-13](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/b0be431318fa39a14f2c83ae318ff9f7dc3a42de) | Check all three funding payments in a day by hand |
| [2024-08-15](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/e421773c3ed5b07f19c79467c63bcadfb85b692e) | Count missing marks and reject spot and perp gaps of 20% or more |
| [2024-08-17](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/801c6f6f2d591c2271029d21344bde6951d2d161) | Make sure the next candle can't change the signal |
| [2024-08-20](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/ddb9f6e745cf4ad1322b4051b8d0bc891044caa1) | Cache forecasts across strategy runs |
| [2024-08-23](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/e649ee43fc4992a443aefb11a3fff3ba5c7b276d) | Apply the same trading costs to the optimizer and the baselines |
| [2024-08-25](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/4f88c027b6dfd211cb01e6695989250e45faa4b8) | Measure margin shortfalls with wallet transfers turned off |
| [2024-08-27](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/211aa7ee445a0efde2c31ebc92d0e8623d61e257) | Stress the hedge with higher margin and a one-hour delay |
| [2024-08-30](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/87354c2d2e698f24f06ffcdb121c5c49160b4700) | Give each parallel strategy run its own ledger |
| [2024-09-01](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/f52714d059780f171fe4e9405a733615bf80493d) | Score forecasts by squared error and rank correlation |
| [2024-09-04](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/436360478461b46bac39172deb6d4fd84a70247e) | Compare predicted and realized risk for each covariance estimate |
| [2024-09-06](https://github.com/Celine9700/crypto-portfolio-optimizer/commit/806d2056ce5d1e990742c650017a699e2504cc57) | Compare account sizes and fees on matching dates |

</details>

## License

Copyright 2026 Celine Sana. The [Apache License 2.0](LICENSE) covers the original source code, tests and build scripts, subject to the exclusions below. See [NOTICE](NOTICE) for attribution.

The Apache license excludes the research optimizer in `optimize.py`, documentation, reports, figures, data and third-party material. Third-party materials remain subject to their own terms.

Celine Sana
