<p align="center"><img src="regime_desk.png" width="96" alt="Regime Desk logo"></p>

<h1 align="center">Hidden Markov Regime Switching</h1>

<p align="center">
Real-time identification of volatility regimes in financial markets<br>
with a three-state Gaussian hidden Markov model, estimated by Baum–Welch and filtered online.
</p>

---

## Abstract

Volatility in financial markets is not constant: it clusters into persistent periods of calm, normal and turbulent trading. This project models intraday volatility as the observable output of an unobserved Markov chain with three states (LOW, MED, HIGH). Parameters are estimated by maximum likelihood with the Baum–Welch (EM) algorithm on historical bars of the same frequency that is later monitored live, and the posterior regime probabilities are updated bar by bar with the forward (Hamilton) filter, using only information available at the time of each bar. The model is delivered as **Regime Desk**, a desktop dashboard that streams prices from free or institutional data feeds and colours each candle by its filtered regime. It can be used for risk scaling, execution timing and quote-width decisions.

## 1. Model

### 1.1 Observation

For each bar $t$ with high $H_t$, low $L_t$ and previous close $C_{t-1}$, the log true range is

$$
TR_t = \ln\frac{\max(H_t, C_{t-1})}{\min(L_t, C_{t-1})},
$$

which includes gaps between consecutive bars and is defined for feeds whose bars carry a single price. The observation is the logarithm of a short average true range,

$$
y_t = \ln\Big(\tfrac{1}{k}\textstyle\sum_{j=0}^{k-1} TR_{t-j}\Big), \qquad k = 10 .
$$

The average removes the tick-size discreteness of single-bar ranges, which otherwise produces spurious one-bar regimes (one tick versus two ticks). The logarithm makes the right-skewed range distribution approximately Gaussian.

### 1.2 Hidden state and emissions

The regime $S_t \in \{1,2,3\}$ follows a first-order homogeneous Markov chain with transition matrix

$$
P_{ij} = \Pr(S_{t+1}=j \mid S_t=i),
$$

and, conditional on the regime, the observation is Gaussian:

$$
y_t \mid S_t = i \;\sim\; \mathcal{N}(\mu_i, \sigma_i^2).
$$

States are ordered after estimation so that $\mu_1 < \mu_2 < \mu_3$ (LOW, MED, HIGH). The expected duration of regime $i$ is $1/(1-P_{ii})$ bars.

### 1.3 Estimation

The parameters $\theta = (P, \mu, \sigma)$ are estimated by the Baum–Welch algorithm on up to 5,000 historical bars:

- **E-step:** scaled forward–backward recursions give the smoothed probabilities $\gamma_t(i)$ and the expected transition counts $\xi_t(i,j)$.
- **M-step:** closed-form updates of $P$, $\mu$ and $\sigma$, with a variance floor to prevent degenerate components.
- Iteration stops when the relative improvement of the log-likelihood falls below $10^{-5}$.

History is split at time gaps (overnight, weekends, lunch breaks) into independent sequences, so that the last bar of one session is never treated as the predecessor of the first bar of the next. When the whole averaging window is flat, the bar is treated as a missing observation: the chain advances in time but no likelihood term is added. This avoids the bias of deleting flat bars, which would join bars that are not consecutive.

### 1.4 Online filtering

Live regimes are obtained with the forward filter. For every closed bar,

$$
\text{prediction:}\quad \Pr(S_t=j \mid y_{1:t-1}) = \sum_i P_{ij}\,\Pr(S_{t-1}=i \mid y_{1:t-1}),
$$

$$
\text{update:}\quad \Pr(S_t=j \mid y_{1:t}) \;\propto\; \phi\!\left(\frac{y_t-\mu_j}{\sigma_j}\right)\frac{1}{\sigma_j}\,\Pr(S_t=j \mid y_{1:t-1}),
$$

and the displayed regime is the maximum a posteriori state. All recursions are computed in log space (log-sum-exp), so long sequences do not underflow. The filter is first run through the calibration history so that the live belief starts from an informed state. Because only past and current bars enter each update, the regime labels contain no look-ahead bias, unlike smoothed (Viterbi or forward–backward) labels.

## 2. Data sources

| Source | Coverage | Latency | Bar sizes | Status |
|---|---|---|---|---|
| Yahoo Finance | Equities, ETFs, indices, FX, crypto across major exchanges | Real-time in the US; ~15 min delayed elsewhere | 1 m – 1 h | Tested |
| Binance | Crypto spot | Real-time, trade by trade (WebSocket) | 1 s – 1 h | Tested |
| Interactive Brokers | Per market-data subscription | Tick by tick | 1 s – 1 h | Implemented, untested |
| Bloomberg (Desktop API) | Per terminal licence | Real-time | 1 m – 1 h | Implemented, untested |
| LSEG Workspace | Per licence | Real-time | 1 m – 1 h | Implemented, untested |

All providers implement one interface (`history` and live bar stream), so the model does not depend on the feed. Bars close on clock boundaries; intervals with no trade produce flat bars, and the observed feed lag is reported in the statistics panel.

Supported markets include the US (NYSE/Nasdaq), Euronext (Paris, Amsterdam, Brussels, Lisbon, Milan, Oslo, Dublin, Athens), London, Xetra, SIX, Tokyo, Hong Kong, Toronto, Australia, FX and crypto. Each market has its exchange time zone, trading hours and lunch breaks. Instruments can be found by company name through a searchable symbol box, or picked from a list of the market's most traded names.

## 3. Installation and use

Requirements: Python 3.10 or later with Tk support.

```bash
git clone https://github.com/Rigojohn/HiddenMarkovRegimeSwitching.git
cd HiddenMarkovRegimeSwitching
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python regime_desk.py
```

Select a source, market, symbol and bar size, then start the feed. The model calibrates on history of the chosen bar size and prints a report to the terminal: the typical ATR of each regime, its persistence $P_{ii}$, its expected duration and its share of history. Optional feeds need their own packages (`ibapi`, `blpapi`, `lseg-data`) and a running, licensed client.

## 4. Repository contents

| File | Description |
|---|---|
| `regime_desk.py` | Application: data providers, HMM estimation and filtering, dashboard |
| `regime_lesson.html` | Step-by-step explanation of the model with a worked example and an interactive filter simulator |
| `requirements.txt` | Python dependencies |
| `icons/`, `regime_desk.svg`, `regime_desk.png` | Application icon |

## 5. Limitations

- Three regimes are fixed a priori; no information criterion is used to select the number of states.
- Emissions are Gaussian in log-ATR; heavy tails within a regime are not modelled.
- The transition matrix is time-homogeneous and does not depend on covariates such as time of day or scheduled announcements.
- Exchange holidays are not modelled; on a holiday no bars arrive.
- Delayed feeds (Yahoo outside the US) are suitable for analysis but not for execution.

## References

1. Hamilton, J. D. (1989). A new approach to the economic analysis of nonstationary time series and the business cycle. *Econometrica*, 57(2), 357–384.
2. Baum, L. E., Petrie, T., Soules, G., & Weiss, N. (1970). A maximization technique occurring in the statistical analysis of probabilistic functions of Markov chains. *The Annals of Mathematical Statistics*, 41(1), 164–171.
3. Rabiner, L. R. (1989). A tutorial on hidden Markov models and selected applications in speech recognition. *Proceedings of the IEEE*, 77(2), 257–286.
4. Dempster, A. P., Laird, N. M., & Rubin, D. B. (1977). Maximum likelihood from incomplete data via the EM algorithm. *Journal of the Royal Statistical Society, Series B*, 39(1), 1–38.
5. Ang, A., & Timmermann, A. (2012). Regime changes and financial markets. *Annual Review of Financial Economics*, 4, 313–337.
