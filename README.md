<p align="center"><img src="regime_desk.png" width="96" alt="Regime Desk logo"></p>

# Regime Desk

Live Markov regime-switching dashboard for any market. Each candle is coloured by the volatility regime the model believes the market is in — **LOW / MED / HIGH** — updated bar by bar as prices arrive.

## Model
- Observation: log of the 10-bar ATR (true range), so a single noisy bar does not flip the regime.
- A 3-state Gaussian hidden Markov model is fitted with an own Baum-Welch implementation (log-space, transitions counted only between consecutive bars).
- Calibration runs on the **same bar size** that is later filtered live; the live regime is the forward-filter probability, no look-ahead.

## Data sources
| Source | Coverage | Latency | Bars |
|---|---|---|---|
| Yahoo Finance | stocks, ETFs, indices, FX, crypto, all major exchanges | ~15 min delayed outside the US | 1m–1h |
| Binance | crypto | real-time, trade by trade | 1s–1h |
| Interactive Brokers | per subscription | tick-by-tick | 1s–1h |
| Bloomberg (blpapi) | per licence | real-time | 1m–1h |
| LSEG Workspace | per licence | real-time | 1m–1h |

IB, Bloomberg and LSEG adapters are written but untested (no licences).

The symbol box is searchable: type a company name and press Enter, or open the list of the selected market ranked by traded value. Market hours, lunch breaks and exchange time zones are handled per market.

## Run
```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python regime_desk.py
```
Requires a Python build with tkinter.

## Lesson
`regime_lesson.html` is a step-by-step explanation of the model (in Greek) with a worked example and an interactive filter simulator — open it in a browser.
