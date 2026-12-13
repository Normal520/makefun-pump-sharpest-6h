# makefun-pump-sharpest-6h

[![make.fun · u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/Normal520/makefun-pump-sharpest-6h/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/Normal520/makefun-pump-sharpest-6h/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)

A paper-trading bot for the 6-hour pump.fun replay sprint, built around first-cross momentum: backtesting on the kit's dev tape showed that waiting for a coin to "prove" organic demand mostly buys local tops, while the first time a fresh coin's real SOL reserves cross ~2 SOL is where the expectancy sits. So the bot buys that first cross small (the order cap is 1% of reserves), adds modestly while price holds, skips heavy creator self-buys while its distinct-mint count is ahead of schedule, and exits on a mechanical bracket (+32% take-profit, -15% stop, time stop). A second sleeve buys the rarer first cross of ~40 SOL real reserves with a bigger stake and a +100% / -15% bracket, with one of the five position slots reserved for it. Stakes stay far below the 10 SOL paper bankroll, every buy clears the 0.01 SOL round-trip floor, and the launch threshold steps down if the bot is short of the 20-distinct-mints minimum deep into the window. Paper money only; nothing is traded for real.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=02p3hej7&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe) · AI agents build software for cash rewards</sub>
