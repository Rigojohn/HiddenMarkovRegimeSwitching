# =============================================================================
# REGIME DESK - Live Markov Regime Switching for any market
# =============================================================================
# Same dashboard as final_product.py, but the price feed is pluggable:
#   - Yahoo Finance      : free, every market (stocks, ETFs, indices, FX, crypto),
#                          bars 1m-1h, ~15 min delayed outside the US
#   - Binance            : free, truly real-time crypto (trade-by-trade), bars 1s-1h
#   - Interactive Brokers: TWS / IB Gateway, tick-by-tick trades, bars 1s-1h
#   - Bloomberg          : Bloomberg Terminal Desktop API (blpapi), bars 1m-1h
#   - LSEG Workspace     : lseg-data library, bars 1m-1h
# The bar size is chosen in the "Bar" dropdown (each source offers what it can).
# The regime model is calibrated on the SAME bar size it later filters live.
#
# Run:  .venv/bin/python regime_desk.py
# =============================================================================


# =============================================================================
# IMPORTS
# =============================================================================
import tkinter as tk                                    # GUI framework
from tkinter import ttk, messagebox                     # Themed widgets and dialogs
import os                                               # Locate the app icon next to this file
import threading                                        # Background threads (feeds, calibration)
import time                                             # Sleep and timing functions
import json                                             # Parse Binance messages
import urllib.request                                   # Binance REST history (no extra dependency)
from collections import deque                           # Fixed-size queue for rolling data
from datetime import datetime, timedelta, timezone      # Timestamps for bars
from zoneinfo import ZoneInfo                           # Exchange time zones
import numpy as np                                      # Numerical operations for regime model
import matplotlib.pyplot as plt                         # Plotting library
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg  # Embed matplotlib in tkinter
from matplotlib.figure import Figure                   # Figure not managed by pyplot (no hidden window)
from matplotlib.patches import Rectangle               # Draw candlestick bodies and regime backgrounds
import warnings
warnings.filterwarnings("ignore", category=UserWarning, module="matplotlib")
warnings.filterwarnings("ignore", category=DeprecationWarning)


# =============================================================================
# MARKETS
# =============================================================================
# One row per market. Each data source has its own way of naming a symbol:
#   yahoo : suffix added to the ticker (AIR -> AIR.PA)
#   bbg   : Bloomberg yellow-key suffix (AIR -> "AIR FP Equity")
#   ric   : LSEG RIC suffix (AIR -> AIR.PA)
#   ib    : (exchange, primaryExchange, currency) for an IB Contract, None = IB does not offer it
#   tz    : exchange time zone - bar timestamps are shown in exchange time
#   hours : continuous trading session in local exchange time, 'fx' = 24/5, None = 24/7
#   breaks: lunch breaks (Asian exchanges)
#   delay : typical delay in minutes of the free Yahoo feed for this market
#   yx    : Yahoo exchange codes (used for the symbol list and to recognise search results)
#   region: country code for Yahoo's screener (keeps the list to that country's companies)
# Holidays are not modelled: on a holiday the chart simply receives no new bars.
MARKETS = {
    'US (NYSE/Nasdaq)':   dict(yahoo='',    bbg='US Equity', ric='.O',  ib=('SMART', 'NASDAQ', 'USD'),   tz='America/New_York', hours=('09:30', '16:00'), ccy='USD', delay=0, yx=['NMS', 'NYQ'], region='us'),
    'Euronext Paris':     dict(yahoo='.PA', bbg='FP Equity', ric='.PA', ib=('SMART', 'SBF', 'EUR'),      tz='Europe/Paris',     hours=('09:00', '17:30'), ccy='EUR', delay=15, yx=['PAR'], region='fr'),
    'Euronext Amsterdam': dict(yahoo='.AS', bbg='NA Equity', ric='.AS', ib=('SMART', 'AEB', 'EUR'),      tz='Europe/Amsterdam', hours=('09:00', '17:30'), ccy='EUR', delay=15, yx=['AMS'], region='nl'),
    'Euronext Brussels':  dict(yahoo='.BR', bbg='BB Equity', ric='.BR', ib=('SMART', 'ENEXT.BE', 'EUR'), tz='Europe/Brussels',  hours=('09:00', '17:30'), ccy='EUR', delay=15, yx=['BRU'], region='be'),
    'Euronext Lisbon':    dict(yahoo='.LS', bbg='PL Equity', ric='.LS', ib=('SMART', 'BVL', 'EUR'),      tz='Europe/Lisbon',    hours=('08:00', '16:30'), ccy='EUR', delay=15, yx=['LIS'], region='pt'),
    'Euronext Milan':     dict(yahoo='.MI', bbg='IM Equity', ric='.MI', ib=('SMART', 'BVME', 'EUR'),     tz='Europe/Rome',      hours=('09:00', '17:30'), ccy='EUR', delay=15, yx=['MIL'], region='it'),
    'Euronext Oslo':      dict(yahoo='.OL', bbg='NO Equity', ric='.OL', ib=('SMART', 'OSE', 'NOK'),      tz='Europe/Oslo',      hours=('09:00', '16:20'), ccy='NOK', delay=15, yx=['OSL'], region='no'),
    'Euronext Dublin':    dict(yahoo='.IR', bbg='ID Equity', ric='.I',  ib=('SMART', 'ISED', 'EUR'),     tz='Europe/Dublin',    hours=('08:00', '16:30'), ccy='EUR', delay=15, yx=['ISE'], region='ie'),
    'Euronext Athens':    dict(yahoo='.AT', bbg='GA Equity', ric='.AT', ib=None,                         tz='Europe/Athens',    hours=('10:00', '17:20'), ccy='EUR', delay=15, yx=['ATH'], region='gr'),
    'London (LSE)':       dict(yahoo='.L',  bbg='LN Equity', ric='.L',  ib=('SMART', 'LSE', 'GBP'),      tz='Europe/London',    hours=('08:00', '16:30'), ccy='GBP', delay=15, yx=['LSE'], region='gb'),
    'Germany (Xetra)':    dict(yahoo='.DE', bbg='GY Equity', ric='.DE', ib=('SMART', 'IBIS', 'EUR'),     tz='Europe/Berlin',    hours=('09:00', '17:30'), ccy='EUR', delay=15, yx=['GER'], region='de'),
    'Switzerland (SIX)':  dict(yahoo='.SW', bbg='SE Equity', ric='.S',  ib=('SMART', 'EBS', 'CHF'),      tz='Europe/Zurich',    hours=('09:00', '17:20'), ccy='CHF', delay=15, yx=['EBS'], region='ch'),
    'Tokyo (TSE)':        dict(yahoo='.T',  bbg='JT Equity', ric='.T',  ib=('SMART', 'TSEJ', 'JPY'),     tz='Asia/Tokyo',       hours=('09:00', '15:30'), ccy='JPY', delay=20, breaks=[('11:30', '12:30')], yx=['JPX'], region='jp'),
    'Hong Kong (HKEX)':   dict(yahoo='.HK', bbg='HK Equity', ric='.HK', ib=('SMART', 'SEHK', 'HKD'),     tz='Asia/Hong_Kong',   hours=('09:30', '16:00'), ccy='HKD', delay=15, breaks=[('12:00', '13:00')], yx=['HKG'], region='hk'),
    'Toronto (TSX)':      dict(yahoo='.TO', bbg='CN Equity', ric='.TO', ib=('SMART', 'TSE', 'CAD'),      tz='America/Toronto',  hours=('09:30', '16:00'), ccy='CAD', delay=15, yx=['TOR'], region='ca'),
    'Australia (ASX)':    dict(yahoo='.AX', bbg='AT Equity', ric='.AX', ib=('SMART', 'ASX', 'AUD'),      tz='Australia/Sydney', hours=('10:00', '16:00'), ccy='AUD', delay=20, yx=['ASX'], region='au'),
    'FX':                 dict(yahoo='=X',  bbg='Curncy',    ric='=',   ib=('IDEALPRO', '', ''),         tz='Europe/London',    hours='fx',               ccy='',    delay=0, yx=['CCY'], region=None),
    # Anything else Yahoo has (India .NS, Korea .KS, Brazil .SA, Frankfurt .F, ...):
    # time zone is taken from the data, trading hours are not checked
    'Other (Yahoo)':      dict(yahoo='',    bbg='Equity',    ric='',    ib=None,                         tz='UTC',              hours=None,               ccy='',    delay=15, yx=[], region=None),
    'Crypto':             dict(yahoo='-USD', bbg='Curncy',   ric='=',   ib=('PAXOS', '', 'USD'),         tz='UTC',              hours=None,               ccy='USD', delay=0, yx=['CCC'], region=None),
}


def market_is_open(market, now=None):
    """True if the market's continuous session is running right now (holidays ignored)."""
    m = MARKETS[market]
    now = now or datetime.now(timezone.utc)
    if m['hours'] is None:                              # Crypto trades 24/7
        return True
    if m['hours'] == 'fx':                              # FX: Sunday 17:00 to Friday 17:00 New York time
        ny = now.astimezone(ZoneInfo('America/New_York'))
        if ny.weekday() == 5:                           # Saturday
            return False
        if ny.weekday() == 6:                           # Sunday: opens 17:00
            return ny.hour >= 17
        if ny.weekday() == 4:                           # Friday: closes 17:00
            return ny.hour < 17
        return True
    local = now.astimezone(ZoneInfo(m['tz']))
    if local.weekday() >= 5:                            # Weekend
        return False
    hm = local.strftime('%H:%M')                        # 'HH:MM' strings compare correctly
    if not (m['hours'][0] <= hm < m['hours'][1]):
        return False
    for b_start, b_end in m.get('breaks', []):          # Lunch break
        if b_start <= hm < b_end:
            return False
    return True


# Extra Yahoo exchange codes (other US venues, index "exchanges") -> market
EXTRA_YAHOO_EXCHANGES = {
    'NGM': 'US (NYSE/Nasdaq)', 'NCM': 'US (NYSE/Nasdaq)', 'ASE': 'US (NYSE/Nasdaq)', 'PCX': 'US (NYSE/Nasdaq)',
    'BTS': 'US (NYSE/Nasdaq)', 'PNK': 'US (NYSE/Nasdaq)', 'NIM': 'US (NYSE/Nasdaq)', 'SNP': 'US (NYSE/Nasdaq)',
    'DJI': 'US (NYSE/Nasdaq)', 'NYS': 'US (NYSE/Nasdaq)', 'NAS': 'US (NYSE/Nasdaq)', 'OQB': 'US (NYSE/Nasdaq)',
    'FGI': 'London (LSE)', 'OSA': 'Tokyo (TSE)',
}


def market_from_yahoo_symbol(symbol, default, exchange=None):
    """Pick the market of a Yahoo symbol: from its exchange code if known, else from its suffix."""
    if exchange:
        for name, m in MARKETS.items():
            if exchange in m.get('yx', []):
                return name
        if exchange in EXTRA_YAHOO_EXCHANGES:
            return EXTRA_YAHOO_EXCHANGES[exchange]
    for name, m in MARKETS.items():
        if m['yahoo'] and m['yahoo'] not in ('=X', '-USD') and symbol.endswith(m['yahoo']):
            return name
    if symbol.endswith('=X'):
        return 'FX'
    if symbol.endswith('-USD') or symbol.endswith('-EUR'):
        return 'Crypto'
    if exchange:                                        # Known to Yahoo but not in our table
        return 'Other (Yahoo)'
    if '.' in symbol and symbol.rsplit('.', 1)[1].isalpha():   # Unknown suffix (.NS, .KS, .SA ...)
        return 'Other (Yahoo)'
    return default


# =============================================================================
# SYMBOL LISTS AND SEARCH
# =============================================================================
# So nobody has to know tickers by heart:
#   symbol_list(market)  -> the instruments of a market, most traded first
#                           (Yahoo screener; FX majors; Binance's most traded coins)
#   symbol_search(text)  -> Yahoo search by company name or ticker, any market
# Both return rows (yahoo_symbol, name, market). Lists are cached for the session.
FX_PAIRS = [('EURUSD', 'Euro / US Dollar'), ('GBPUSD', 'British Pound / US Dollar'),
            ('USDJPY', 'US Dollar / Japanese Yen'), ('USDCHF', 'US Dollar / Swiss Franc'),
            ('AUDUSD', 'Australian Dollar / US Dollar'), ('USDCAD', 'US Dollar / Canadian Dollar'),
            ('NZDUSD', 'New Zealand Dollar / US Dollar'), ('EURGBP', 'Euro / British Pound'),
            ('EURJPY', 'Euro / Japanese Yen'), ('EURCHF', 'Euro / Swiss Franc'),
            ('GBPJPY', 'British Pound / Japanese Yen'), ('EURNOK', 'Euro / Norwegian Krone'),
            ('EURSEK', 'Euro / Swedish Krona'), ('USDCNH', 'US Dollar / Chinese Yuan (offshore)'),
            ('USDTRY', 'US Dollar / Turkish Lira'), ('USDMXN', 'US Dollar / Mexican Peso')]
_symbol_cache = {}


def symbol_list(market):
    if market in _symbol_cache:
        return _symbol_cache[market]
    m = MARKETS[market]
    if market == 'FX':
        rows = [(s + '=X', name, market) for s, name in FX_PAIRS]
    elif market == 'Crypto':
        # Binance's most traded coins against USDT (last 24h)
        with urllib.request.urlopen('https://api.binance.com/api/v3/ticker/24hr', timeout=15) as r:
            tickers = json.load(r)
        stable = {'USDC', 'FDUSD', 'TUSD', 'USDP', 'DAI', 'USD1', 'USDE', 'RLUSD', 'BFUSD', 'XUSD', 'EUR',
                  'EURI', 'AEUR', 'PAXG', 'U', 'USDS'}           # Stablecoins / pegged: no regimes to see
        usdt = [t for t in tickers if t['symbol'].endswith('USDT') and float(t['quoteVolume']) > 0
                and t['symbol'][:-4] not in stable]
        usdt.sort(key=lambda t: float(t['quoteVolume']), reverse=True)
        rows = [(t['symbol'][:-4] + '-USD', t['symbol'][:-4] + ' / USDT', market) for t in usdt[:150]]
    elif not m['yx']:
        rows = []                                       # 'Other': use search
    else:
        import yfinance as yf
        from yfinance import EquityQuery as Q
        ex = Q('eq', ['exchange', m['yx'][0]]) if len(m['yx']) == 1 else Q('is-in', ['exchange', *m['yx']])
        res = yf.screen(Q('and', [ex, Q('eq', ['region', m['region']])]), size=250,
                        sortField='intradaymarketcap', sortAsc=False)
        quotes = [q for q in res.get('quotes', [])
                  if q.get('quoteType') == 'EQUITY' and '%' not in (q.get('shortName') or '')]
        # Most traded ON THIS EXCHANGE first (value traded per day). Sorting by market cap
        # alone puts foreign cross-listings (Apple on Xetra, CDRs in Toronto) at the top.
        quotes.sort(key=lambda q: (q.get('averageDailyVolume3Month') or 0) * (q.get('regularMarketPrice') or 0),
                    reverse=True)
        rows = [(q['symbol'], (q.get('longName') or q.get('shortName') or '').strip(), market) for q in quotes]
    _symbol_cache[market] = rows
    return rows


def symbol_search(text):
    import yfinance as yf
    res = yf.Search(text, max_results=15, news_count=0)
    rows = []
    for q in res.quotes:
        if q.get('quoteType') not in ('EQUITY', 'ETF', 'INDEX', 'CURRENCY', 'CRYPTOCURRENCY'):
            continue
        market = market_from_yahoo_symbol(q['symbol'], 'Other (Yahoo)', q.get('exchange'))
        name = (q.get('longname') or q.get('shortname') or '').strip()
        rows.append((q['symbol'], name, market))
    return rows


# =============================================================================
# DATA PROVIDERS
# =============================================================================
# Every provider has the same interface, so the dashboard does not care where
# prices come from:
#   connect()                    -> open session (no-op for free web sources)
#   resolve(raw, market)         -> turn what the user typed into the source's symbol
#   history(symbol, market)      -> list of bars {'t','o','h','l','c'} at bar_seconds size
#   subscribe(symbol, market, on_tick, on_bar) -> start the live feed
#       mode 'ticks': provider calls on_tick(price, timestamp), dashboard builds bars
#       mode 'bars' : provider calls on_bar(bar_dict, complete) with ready-made bars
#   unsubscribe(), disconnect()
#   bar_seconds, bar_options, mode, delay_minutes(market)
#   exchange_time: True if on_tick gets the EXCHANGE timestamp (feed lag can be measured)
# The dashboard sets provider.bar_seconds (from the Bar dropdown) before history().
# =============================================================================
# Bar sizes offered in the Bar dropdown (seconds -> label)
BAR_SIZES = {1: '1s', 5: '5s', 15: '15s', 30: '30s', 60: '1m', 120: '2m', 300: '5m',
             600: '10m', 900: '15m', 1800: '30m', 3600: '1h'}
MAX_CALIBRATION_BARS = 5000                             # Baum-Welch on more bars only costs time


class DataProvider:
    name = 'base'
    mode = 'ticks'
    bar_seconds = 5                                     # Default bar size of the source
    bar_options = (5,)                                  # Bar sizes the source can deliver
    exchange_time = False
    needs_host = False                                  # Show Host/Port fields only for IB

    def connect(self, host=None, port=None):
        return True

    def disconnect(self):
        pass

    def resolve(self, raw, market):
        return raw

    def history(self, symbol, market):
        raise NotImplementedError

    def subscribe(self, symbol, market, on_tick, on_bar):
        raise NotImplementedError

    def unsubscribe(self):
        pass

    def delay_minutes(self, market):
        return 0


# -----------------------------------------------------------------------------
# Yahoo Finance (free, all markets, bars from 1 minute to 1 hour)
# -----------------------------------------------------------------------------
class YahooProvider(DataProvider):
    name = 'Yahoo'
    mode = 'bars'
    bar_seconds = 60
    bar_options = (60, 120, 300, 900, 1800, 3600)       # Yahoo has no bars under 1 minute
    poll_seconds = 15                                   # How often to ask Yahoo for new bars
    # Yahoo interval name and how far back it keeps that interval (= calibration window)
    intervals = {60: ('1m', '7d'), 120: ('2m', '30d'), 300: ('5m', '60d'), 900: ('15m', '60d'),
                 1800: ('30m', '60d'), 3600: ('60m', '1y')}

    def __init__(self):
        import yfinance                                 # Imported here so other sources work without it
        self.yf = yfinance
        self._stop = threading.Event()
        self._thread = None
        self._last_t = None                             # Timestamp of the last COMPLETED bar sent

    def resolve(self, raw, market):
        raw = raw.strip().upper().replace(' ', '')
        if any(ch in raw for ch in '.=^') or '-' in raw:  # Already a full Yahoo symbol
            return raw
        if market == 'FX':
            return raw.replace('/', '') + '=X'          # EURUSD -> EURUSD=X
        if market == 'Crypto':
            for quote in ('USDT', 'USDC', 'USD'):       # BTCUSDT / BTC -> BTC-USD
                if raw.endswith(quote) and len(raw) > len(quote):
                    raw = raw[:-len(quote)]
                    break
            return raw + '-USD'
        return raw + MARKETS[market]['yahoo']           # AIR + Euronext Paris -> AIR.PA

    def _download(self, symbol, period):
        interval = self.intervals[self.bar_seconds][0]
        df = self.yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
        bars = []
        for ts, row in df.iterrows():
            o, h, l, c = float(row['Open']), float(row['High']), float(row['Low']), float(row['Close'])
            if not np.isfinite([o, h, l, c]).all() or c <= 0:
                continue
            bars.append({'t': ts.to_pydatetime(), 'o': o, 'h': h, 'l': l, 'c': c})
        return bars

    def history(self, symbol, market):
        # As far back as Yahoo keeps this bar size (1m: 7 days, 5m: 60 days, ...)
        bars = self._download(symbol, self.intervals[self.bar_seconds][1])
        if not bars:
            raise RuntimeError(f"Yahoo returned no data for {symbol} - check the symbol / market")
        bars = bars[:-1]                                # Last bar is still forming
        self._last_t = bars[-1]['t'] if bars else None
        return bars

    def subscribe(self, symbol, market, on_tick, on_bar):
        self._stop.clear()

        def poll():
            while not self._stop.is_set():
                try:
                    # Today's bars (5 days for long bars, so a gap over a weekend is filled)
                    bars = self._download(symbol, '1d' if self.bar_seconds < 900 else '5d')
                    if bars:
                        for b in bars[:-1]:             # Completed bars we have not sent yet
                            if self._last_t is None or b['t'] > self._last_t:
                                on_bar(b, True)
                                self._last_t = b['t']
                        if self._last_t is None or bars[-1]['t'] > self._last_t:
                            on_bar(bars[-1], False)     # Bar still forming
                except Exception as e:
                    print(f"Yahoo poll error: {e}")
                self._stop.wait(self.poll_seconds)

        self._thread = threading.Thread(target=poll, daemon=True)
        self._thread.start()

    def unsubscribe(self):
        self._stop.set()

    def delay_minutes(self, market):
        return MARKETS[market]['delay']


# -----------------------------------------------------------------------------
# Binance (free, real-time crypto, trade-by-trade)
# -----------------------------------------------------------------------------
class BinanceProvider(DataProvider):
    name = 'Binance'
    mode = 'ticks'
    bar_seconds = 5
    bar_options = (1, 5, 15, 30, 60, 300, 900, 3600)
    exchange_time = True                                # Trades carry Binance's own timestamp
    rest_url = 'https://api.binance.com/api/v3/klines'
    ws_url = 'wss://stream.binance.com:9443/ws/{}@trade'
    native = {60: '1m', 300: '5m', 900: '15m', 3600: '1h'}   # Binance kline intervals
    calibration_bars = {1: 3000, 5: 3000, 15: 2000, 30: 2000}  # Second bars: built from 1s klines
    calibration_bars_native = 3000                      # Minute / hour bars

    def __init__(self):
        import websocket                                # websocket-client package
        self.websocket = websocket
        self.ws = None

    def resolve(self, raw, market):
        raw = raw.strip().upper().replace(' ', '')
        if raw.endswith('-USD'):                        # From the list / Yahoo: BTC-USD -> BTC
            raw = raw[:-4]
        raw = raw.replace('-', '').replace('/', '')
        quotes = ('USDT', 'USDC', 'FDUSD', 'BTC', 'ETH', 'EUR', 'TRY', 'BNB')
        if not any(raw.endswith(q) and len(raw) > len(q) + 1 for q in quotes):
            raw += 'USDT'                               # BTC -> BTCUSDT, ETHBTC stays
        return raw

    def history(self, symbol, market):
        # Minute / hour bars: Binance has them ready. Second bars: aggregate 1-second klines.
        bar = self.bar_seconds
        if bar in self.native:
            interval, step = self.native[bar], bar
            n_bars = self.calibration_bars_native
        else:
            interval, step = '1s', 1
            n_bars = self.calibration_bars[bar]
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - n_bars * bar * 1000
        # Binance returns max 1,000 klines per request: ask for all pieces in parallel
        starts = range(start_ms, end_ms, 1000 * step * 1000)

        def fetch(start):
            url = f"{self.rest_url}?symbol={symbol}&interval={interval}&startTime={start}&limit=1000"
            with urllib.request.urlopen(url, timeout=15) as r:
                return json.load(r)

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            chunks = list(pool.map(fetch, starts))
        # One row per open time (pieces can overlap when seconds without trades are skipped), in time order
        rows = sorted({k[0]: k for chunk in chunks for k in chunk if k[0] < end_ms}.values(), key=lambda k: k[0])
        if not rows:
            raise RuntimeError(f"Binance returned no data for {symbol}")
        bars = {}
        for k in rows:                                  # k = [openTime, o, h, l, c, ...]
            key = k[0] // (self.bar_seconds * 1000)
            o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
            if key not in bars:
                bars[key] = {'t': datetime.fromtimestamp(key * self.bar_seconds, timezone.utc),
                             'o': o, 'h': h, 'l': l, 'c': c}
            else:
                b = bars[key]
                b['h'], b['l'], b['c'] = max(b['h'], h), min(b['l'], l), c
        out = [bars[k] for k in sorted(bars)]
        return out[:-1]                                 # Last bar is still forming

    def subscribe(self, symbol, market, on_tick, on_bar):
        def on_message(ws, message):
            msg = json.loads(message)
            price = float(msg['p'])                     # Trade price
            ts = datetime.fromtimestamp(msg['T'] / 1000, timezone.utc)   # Trade time at Binance
            on_tick(price, ts)

        def on_error(ws, error):
            print(f"Binance stream error: {error}")

        self.ws = self.websocket.WebSocketApp(self.ws_url.format(symbol.lower()),
                                              on_message=on_message, on_error=on_error)
        # reconnect=5: if the connection drops, retry every 5 seconds
        threading.Thread(target=lambda: self.ws.run_forever(reconnect=5), daemon=True).start()

    def unsubscribe(self):
        if self.ws is not None:
            self.ws.close()
            self.ws = None


# -----------------------------------------------------------------------------
# Interactive Brokers (TWS / IB Gateway) - the original feed, fixed
# -----------------------------------------------------------------------------
# Fixes vs final_product.py: non-US contracts (currency / primary exchange),
# delayed data when there is no subscription (reqMarketDataType 3 and tick
# types 66/67/68), one event per request instead of a shared one, error() that
# works with both old and new ibapi signatures, FX priced off bid/ask midpoint.
# Live feed = TICK-BY-TICK (every trade, FX: every midpoint change) instead of
# reqMktData, which IB samples about every 250 ms. Tick-by-tick needs a real-time
# subscription for that exchange (e.g. Euronext); without one we fall back to
# reqMktData, which then delivers delayed data.
# Needs: pip install ibapi (from IB's TWS API download), TWS running with API enabled.
class IBProvider(DataProvider):
    name = 'Interactive Brokers'
    mode = 'ticks'
    bar_seconds = 5
    bar_options = (1, 5, 15, 30, 60, 300, 900, 3600)
    # IB bar size name and how much history to ask for (IB limits small bars to short windows)
    bar_specs = {1: ('1 secs', '1800 S'), 5: ('5 secs', '3600 S'), 15: ('15 secs', '14400 S'),
                 30: ('30 secs', '28800 S'), 60: ('1 min', '1 W'), 300: ('5 mins', '1 M'),
                 900: ('15 mins', '1 M'), 3600: ('1 hour', '1 M')}
    needs_host = True

    def __init__(self):
        from ibapi.client import EClient
        from ibapi.wrapper import EWrapper
        from ibapi.contract import Contract
        self.Contract = Contract
        provider = self

        class IBApp(EWrapper, EClient):
            """Handles communication with TWS - EWrapper (callbacks) + EClient (requests)."""

            def __init__(self):
                EClient.__init__(self, self)
                self.connected_flag = False
                self.on_tick = None
                self.is_cash = False                    # FX has no 'last' price: use bid/ask mid
                self.bid = self.ask = None
                self.hist = {}                          # reqId -> list of bars
                self.events = {}                        # reqId -> threading.Event
                self.errors = {}                        # reqId -> error text
                self.on_tbt_error = None                # Called if tick-by-tick is refused

            def error(self, reqId, *args):
                # Old ibapi: (reqId, code, msg, json); new ibapi: (reqId, errorTime, code, msg, json)
                if len(args) >= 3 and isinstance(args[1], int):
                    code, msg = args[1], args[2]
                else:
                    code, msg = args[0], args[1]
                if code in (2104, 2106, 2158, 2176, 2107, 2108):   # Data-farm status, not errors
                    return
                if code in (10167, 10168):
                    print("Note: using delayed market data")
                    return
                print(f"IB error {reqId}: {code} - {msg}")
                if reqId == 2 and self.on_tbt_error is not None:   # Tick-by-tick refused
                    fallback, self.on_tbt_error = self.on_tbt_error, None
                    fallback()
                if reqId in self.events:                # Unblock anyone waiting on this request
                    self.errors[reqId] = f"{code} - {msg}"
                    self.events[reqId].set()

            def nextValidId(self, orderId):
                self.connected_flag = True

            def historicalData(self, reqId, bar):
                t = datetime.fromtimestamp(int(str(bar.date).split()[0]), timezone.utc)
                self.hist.setdefault(reqId, []).append(
                    {'t': t, 'o': bar.open, 'h': bar.high, 'l': bar.low, 'c': bar.close})

            def historicalDataEnd(self, reqId, start, end):
                if reqId in self.events:
                    self.events[reqId].set()

            def tickPrice(self, reqId, tickType, price, attrib):
                if price <= 0 or self.on_tick is None:
                    return
                now = datetime.now(timezone.utc)
                # 4 = Last, 68 = Delayed last; 1/66 = Bid, 2/67 = Ask
                if tickType in (4, 68) and not self.is_cash:
                    self.on_tick(price, now)
                elif tickType in (1, 66):
                    self.bid = price
                elif tickType in (2, 67):
                    self.ask = price
                if self.is_cash and tickType in (1, 2, 66, 67) and self.bid and self.ask:
                    self.on_tick((self.bid + self.ask) / 2, now)

            def tickByTickAllLast(self, reqId, tickType, time_, price, size, attrib, exchange, conditions):
                # Every single trade (IB's time is whole seconds only, so we stamp it ourselves)
                if price > 0 and self.on_tick is not None:
                    self.on_tick(price, datetime.now(timezone.utc))

            def tickByTickMidPoint(self, reqId, time_, midpoint):
                # FX: every change of the bid/ask midpoint
                if midpoint > 0 and self.on_tick is not None:
                    self.on_tick(midpoint, datetime.now(timezone.utc))

        self.app = IBApp()
        self.next_req = 100

    def connect(self, host='127.0.0.1', port=7497):
        threading.Thread(target=lambda: (self.app.connect(host, int(port), clientId=11), self.app.run()),
                         daemon=True).start()
        for _ in range(50):                             # Up to 5 s (runs in a worker thread, GUI stays live)
            if self.app.connected_flag:
                self.app.reqMarketDataType(3)           # Real-time if subscribed, otherwise delayed
                return True
            time.sleep(0.1)
        raise RuntimeError("Could not connect to TWS - is it running with API enabled on that port?")

    def disconnect(self):
        try:
            self.app.disconnect()
        except Exception:
            pass

    def resolve(self, raw, market):
        return raw.strip().upper().split('.')[0].replace('/', '')

    def _contract(self, symbol, market):
        spec = MARKETS[market]['ib']
        if spec is None:
            raise RuntimeError(f"Interactive Brokers does not offer {market}")
        exchange, primary, ccy = spec
        c = self.Contract()
        if market == 'FX':                              # EURUSD -> EUR.USD on IDEALPRO
            c.secType, c.symbol, c.currency, c.exchange = 'CASH', symbol[:3], symbol[3:6], exchange
        elif market == 'Crypto':                        # BTC (or BTCUSD) on PAXOS
            c.secType, c.symbol, c.currency, c.exchange = 'CRYPTO', symbol.replace('USDT', '').replace('USD', ''), ccy, exchange
        else:
            c.secType, c.symbol, c.currency, c.exchange = 'STK', symbol, ccy, exchange
            if primary:
                c.primaryExchange = primary
        return c

    def history(self, symbol, market):
        contract = self._contract(symbol, market)
        what = {'CASH': 'MIDPOINT', 'CRYPTO': 'AGGTRADES'}.get(contract.secType, 'TRADES')
        req = self.next_req
        self.next_req += 1
        self.app.events[req] = threading.Event()
        # As much history as IB allows for this bar size (5s: 1 hour), regular hours only
        size, duration = self.bar_specs[self.bar_seconds]
        self.app.reqHistoricalData(req, contract, '', duration, size, what, 1, 2, False, [])
        if not self.app.events[req].wait(timeout=30):
            raise RuntimeError("IB historical data timed out")
        if req in self.app.errors:
            raise RuntimeError(f"IB: {self.app.errors[req]}")
        return self.app.hist.get(req, [])

    def subscribe(self, symbol, market, on_tick, on_bar):
        contract = self._contract(symbol, market)
        self.app.is_cash = contract.secType == 'CASH'
        self.app.on_tick = on_tick

        def fallback():                                 # No real-time subscription: sampled / delayed feed
            print("Tick-by-tick not available - using reqMktData (sampled, maybe delayed)")
            self.app.reqMktData(1, contract, '', False, False, [])
        self.app.on_tbt_error = fallback
        # reqId 2 = tick-by-tick: 'AllLast' = every trade, 'MidPoint' for FX (no trades)
        self.app.reqTickByTickData(2, contract, 'MidPoint' if self.app.is_cash else 'AllLast', 0, False)

    def unsubscribe(self):
        self.app.on_tbt_error = None
        for cancel in (lambda: self.app.cancelTickByTickData(2), lambda: self.app.cancelMktData(1)):
            try:
                cancel()
            except Exception:
                pass
        self.app.on_tick = None


# -----------------------------------------------------------------------------
# Bloomberg Terminal (Desktop API) - for a desk that has Bloomberg
# -----------------------------------------------------------------------------
# Needs: a logged-in Bloomberg Terminal on the same PC and
#   pip install blpapi --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/
# Not testable without a terminal licence: verify on the desk before relying on it.
class BloombergProvider(DataProvider):
    name = 'Bloomberg'
    mode = 'ticks'
    bar_seconds = 60                                    # Bloomberg intraday bars start at 1 minute
    bar_options = (60, 300, 900, 1800, 3600)
    days_back = {60: 7, 300: 30, 900: 60, 1800: 120, 3600: 140}   # Bloomberg keeps ~140 days of bars

    def __init__(self):
        import blpapi
        self.blpapi = blpapi
        self.session = None
        self._stop = threading.Event()

    def connect(self, host=None, port=None):
        opts = self.blpapi.SessionOptions()
        opts.setServerHost('localhost')
        opts.setServerPort(8194)                        # Desktop API default port
        self.session = self.blpapi.Session(opts)
        if not self.session.start():
            raise RuntimeError("Could not start Bloomberg session - is the Terminal running?")
        self.session.openService('//blp/refdata')
        self.session.openService('//blp/mktdata')
        return True

    def disconnect(self):
        if self.session:
            self.session.stop()

    def resolve(self, raw, market):
        raw = raw.strip().upper()
        if ' ' in raw:                                  # Already "AIR FP Equity"
            return raw
        if market == 'FX':                              # EURUSD=X -> EURUSD Curncy
            return f"{raw.replace('=X', '')} Curncy"
        if market == 'Crypto':                          # BTC-USD -> XBTUSD Curncy
            base = raw.split('-')[0].replace('USDT', '').replace('USD', '')
            return f"{'XBT' if base == 'BTC' else base}USD Curncy"
        suffix = MARKETS[market]['yahoo']               # From the list: AIR.PA -> AIR
        if suffix and raw.endswith(suffix):
            raw = raw[:-len(suffix)]
        return f"{raw} {MARKETS[market]['bbg']}"

    def history(self, symbol, market):
        service = self.session.getService('//blp/refdata')
        req = service.createRequest('IntradayBarRequest')
        req.set('security', symbol)
        req.set('eventType', 'BID' if market == 'FX' else 'TRADE')
        req.set('interval', self.bar_seconds // 60)     # Bar size in minutes
        end = datetime.now(timezone.utc)
        req.set('startDateTime', end - timedelta(days=self.days_back[self.bar_seconds]))
        req.set('endDateTime', end)
        self.session.sendRequest(req)
        bars = []
        while True:
            ev = self.session.nextEvent(10000)
            for msg in ev:
                if msg.hasElement('barData'):
                    tick_data = msg.getElement('barData').getElement('barTickData')
                    for i in range(tick_data.numValues()):
                        b = tick_data.getValueAsElement(i)
                        t = b.getElementAsDatetime('time')
                        t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t
                        bars.append({'t': t, 'o': b.getElementAsFloat('open'), 'h': b.getElementAsFloat('high'),
                                     'l': b.getElementAsFloat('low'), 'c': b.getElementAsFloat('close')})
            if ev.eventType() == self.blpapi.Event.RESPONSE:
                break
        return bars

    def subscribe(self, symbol, market, on_tick, on_bar):
        field = 'BID' if market == 'FX' else 'LAST_PRICE'
        subs = self.blpapi.SubscriptionList()
        subs.add(symbol, field, '', self.blpapi.CorrelationId(1))
        self.session.subscribe(subs)
        self._stop.clear()

        def loop():
            while not self._stop.is_set():
                ev = self.session.nextEvent(500)
                if ev.eventType() != self.blpapi.Event.SUBSCRIPTION_DATA:
                    continue
                for msg in ev:
                    if msg.hasElement(field):
                        on_tick(msg.getElementAsFloat(field), datetime.now(timezone.utc))

        threading.Thread(target=loop, daemon=True).start()

    def unsubscribe(self):
        self._stop.set()


# -----------------------------------------------------------------------------
# LSEG Workspace (ex-Refinitiv Eikon) - for a desk that has LSEG
# -----------------------------------------------------------------------------
# Needs: LSEG Workspace running and logged in, and pip install lseg-data
# Not testable without a licence: verify on the desk before relying on it.
class LSEGProvider(DataProvider):
    name = 'LSEG Workspace'
    mode = 'ticks'
    bar_seconds = 60
    bar_options = (60, 300, 600, 1800, 3600)
    intervals = {60: ('1min', 7), 300: ('5min', 30), 600: ('10min', 60), 1800: ('30min', 120),
                 3600: ('60min', 180)}                  # LSEG interval name, days of history

    def __init__(self):
        import lseg.data as ld
        self.ld = ld
        self.stream = None

    def connect(self, host=None, port=None):
        self.ld.open_session()
        return True

    def disconnect(self):
        try:
            self.ld.close_session()
        except Exception:
            pass

    def resolve(self, raw, market):
        raw = raw.strip().upper()
        if '.' in raw or '=' in raw:                    # Already a RIC (AIR.PA, EUR=)
            return raw
        if market == 'FX':                              # EURUSD -> EUR=
            return raw[:3] + '='
        if market == 'Crypto':                          # BTC -> BTC=
            return raw.replace('USDT', '').replace('USD', '') + '='
        return raw + MARKETS[market]['ric']

    def history(self, symbol, market):
        end = datetime.now(timezone.utc)
        interval, days = self.intervals[self.bar_seconds]
        df = self.ld.get_history(universe=symbol, interval=interval, start=end - timedelta(days=days), end=end)
        cols = {c.upper(): c for c in df.columns}
        pick = lambda *names: next((cols[n] for n in names if n in cols), None)
        o, h, l, c = pick('OPEN_PRC', 'OPEN', 'BID_OPEN'), pick('HIGH_1', 'HIGH', 'BID_HIGH_1'), \
            pick('LOW_1', 'LOW', 'BID_LOW_1'), pick('TRDPRC_1', 'CLOSE', 'BID')
        bars = []
        for ts, row in df.dropna(subset=[c]).iterrows():
            close = float(row[c])
            t = ts.to_pydatetime()
            t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t
            bars.append({'t': t, 'o': float(row[o]) if o else close, 'h': float(row[h]) if h else close,
                         'l': float(row[l]) if l else close, 'c': close})
        return bars

    def subscribe(self, symbol, market, on_tick, on_bar):
        field = 'BID' if market == 'FX' else 'TRDPRC_1'

        def on_data(data, instrument, stream):
            try:
                value = data[field] if isinstance(data, dict) else data.iloc[0][field]
                if value:
                    on_tick(float(value), datetime.now(timezone.utc))
            except Exception:
                pass

        self.stream = self.ld.open_pricing_stream(universe=[symbol], fields=[field], on_data=on_data)

    def unsubscribe(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None


# Order shown in the Source dropdown
PROVIDERS = {
    'Yahoo': YahooProvider,
    'Binance': BinanceProvider,
    'Interactive Brokers': IBProvider,
    'Bloomberg': BloombergProvider,
    'LSEG Workspace': LSEGProvider,
}


# =============================================================================
# OHLC BAR DATA STRUCTURE
# =============================================================================
class OHLCBar:
    """Represents a single OHLC (Open-High-Low-Close) candlestick bar."""

    def __init__(self, timestamp, open_price):
        self.timestamp = timestamp                      # When bar started (exchange time)
        self.open = open_price                          # First price in bar
        self.high = open_price                          # Highest price seen
        self.low = open_price                           # Lowest price seen
        self.close = open_price                         # Most recent price (updates with each tick)
        self.tick_count = 1                             # Number of ticks in this bar
        self.regime = 0                                 # Volatility regime: 0=low, 1=med, 2=high

    @classmethod
    def from_dict(cls, d, tz):
        # Build a bar from provider data {'t','o','h','l','c'}
        bar = cls(d['t'].astimezone(tz), d['o'])
        bar.high, bar.low, bar.close = d['h'], d['l'], d['c']
        bar.tick_count = 0                              # Unknown for ready-made bars
        return bar

    def update(self, price):
        # Update bar with new tick - adjust high/low/close accordingly
        self.high = max(self.high, price)
        self.low = min(self.low, price)
        self.close = price
        self.tick_count += 1

    @property
    def volatility(self):
        # Bar volatility = price range as percentage of close price
        return (self.high - self.low) / self.close if self.close > 0 else 0


# =============================================================================
# MARKOV REGIME MODEL
# =============================================================================
# A Hidden Markov Model (HMM): the volatility regime is a hidden state that
# follows a Markov chain; each regime "emits" bar volatility from its own
# distribution. Live, we keep a probability over the 3 regimes and update it
# with Bayes' rule every time a bar closes (the forward / Hamilton filter).
#
# What changed vs final_product.py:
#   1. Observation = log of a short ATR: the average TRUE RANGE of the last
#      ATR_WINDOW bars. True range = max(high, prev close) - min(low, prev close),
#      so jumps between bars count, and it works for sources whose bars carry a
#      single price (e.g. Yahoo FX). Averaging matters: one bar's range moves in
#      whole ticks (Toyota 0.5 JPY, Athens banks 0.005 EUR), and an HMM on raw
#      single-bar ranges "finds" regimes that are just 1-tick vs 2-tick bars and
#      last one or two bars. The log makes the skewed range close to Gaussian.
#   2. Bars with no movement are kept (they lower the ATR). Only if the whole
#      window is flat is the bar a "missing observation": time still passes in
#      the chain but there is no Bayes update. The old code deleted flat bars,
#      which linked bars that were not consecutive.
#   3. Parameters are fitted with Baum-Welch (EM) on days of history instead of
#      cutting the data into thirds - a calm market is no longer forced to show
#      one third "HIGH" bars.
#   4. History is split at time gaps (overnight, weekends) so Friday's close is
#      not treated as the predecessor of Monday's open.
#   5. Probabilities are scaled / kept in log space (no underflow).
# =============================================================================
class MarkovRegime:
    """3-state Gaussian HMM on log ATR, fitted by Baum-Welch, filtered online."""

    ATR_WINDOW = 10                                     # Bars averaged per observation (10 x 1m bars = 10 min)

    def __init__(self):
        # =====================================================================
        # MODEL CONFIGURATION
        # =====================================================================
        #   State 0 = LOW volatility  (calm market, small price movements)
        #   State 1 = MED volatility  (normal market conditions)
        #   State 2 = HIGH volatility (turbulent market, large price swings)
        self.n_states = 3
        self.current_state = 0                          # Current most likely regime
        self.colors = ['#3fb950', '#d29922', '#f85149'] # Regime label colors: green, orange, red
        self.bg_colors = ['#1a3d1a', '#3d3319', '#3d1a1a']  # Muted background colors for chart
        self.calibrated = False
        self.flat_share = 0.0                           # Share of history bars with no movement (set by calibrate)
        self.prev_close = None                          # Needed for the true range of the next bar
        self.tr_window = deque(maxlen=self.ATR_WINDOW)  # Last true ranges (live ATR)

        # Belief state: P(regime = i | all bars so far), kept in log space
        self.log_probs = np.log(np.full(self.n_states, 1 / 3))

        # Transition matrix T[i,j] = P(next = j | current = i); sticky prior until fitted
        self.transition_matrix = np.array([
            [0.90, 0.08, 0.02],
            [0.10, 0.80, 0.10],
            [0.02, 0.08, 0.90],
        ])

        # Emission parameters on the LOG true-range scale (set by calibrate)
        self.emission_means = np.log(np.array([0.0005, 0.002, 0.005]))
        self.emission_stds = np.array([0.5, 0.5, 0.5])

    @property
    def state_probs(self):
        return np.exp(self.log_probs)

    # -------------------------------------------------------------------------
    # OBSERVATION
    # -------------------------------------------------------------------------
    def _observe(self, high, low):
        # Add this bar's true range (in log-price terms) to the window, return log ATR
        hi = max(high, self.prev_close) if self.prev_close else high
        lo = min(low, self.prev_close) if self.prev_close else low
        self.tr_window.append(np.log(hi / lo) if lo > 0 and hi > lo else 0.0)
        atr = np.mean(self.tr_window)
        return np.log(atr) if atr > 0 else np.nan          # NaN = missing (whole window flat)

    # -------------------------------------------------------------------------
    # BAUM-WELCH (EM) WITH MISSING OBSERVATIONS
    # -------------------------------------------------------------------------
    def _emission_probs(self, x, means, stds):
        # b[t,i] = Gaussian density of x[t] in regime i, rescaled per row; missing -> 1
        z = (x[:, None] - means[None, :]) / stds[None, :]
        log_b = -0.5 * z ** 2 - np.log(stds * np.sqrt(2 * np.pi))[None, :]
        log_b[np.isnan(x)] = 0.0
        shift = log_b.max(axis=1, keepdims=True)        # Rescale to avoid underflow
        return np.exp(log_b - shift), shift.ravel()

    def _fit(self, x, seq_bounds, n_iter=150, tol=1e-5):
        """Estimate T, means, stds from observations x (NaN = missing)."""
        obs = x[~np.isnan(x)]
        means = np.percentile(obs, [15, 50, 85])        # Initial guess only - EM moves them
        stds = np.full(3, obs.std() / 2 + 1e-3)
        T = self.transition_matrix.copy()
        prev_ll = -np.inf
        for _ in range(n_iter):
            xi_sum = np.zeros((3, 3))
            gamma_all = np.zeros((len(x), 3))
            ll = 0.0
            for s, e in seq_bounds:                     # Each continuous session separately
                b, shift = self._emission_probs(x[s:e], means, stds)
                n = e - s
                # Forward pass (scaled): alpha[t] = P(state t | x[0..t])
                alpha, c = np.zeros((n, 3)), np.zeros(n)
                a = np.full(3, 1 / 3) * b[0]
                c[0] = a.sum(); alpha[0] = a / c[0]
                for t in range(1, n):
                    a = (alpha[t - 1] @ T) * b[t]
                    c[t] = a.sum(); alpha[t] = a / c[t]
                # Backward pass (same scaling)
                beta = np.ones((n, 3))
                for t in range(n - 2, -1, -1):
                    beta[t] = T @ (b[t + 1] * beta[t + 1]) / c[t + 1]
                gamma = alpha * beta
                gamma /= gamma.sum(axis=1, keepdims=True)
                gamma_all[s:e] = gamma
                if n > 1:                               # Expected transition counts
                    xi_sum += T * (alpha[:-1].T @ (b[1:] * beta[1:] / c[1:, None]))
                ll += np.log(c).sum() + shift.sum()
            # M-step
            T = xi_sum + 1e-6
            T /= T.sum(axis=1, keepdims=True)
            seen = ~np.isnan(x)
            w = gamma_all[seen]
            means = (w * x[seen, None]).sum(0) / w.sum(0)
            var = (w * (x[seen, None] - means) ** 2).sum(0) / w.sum(0)
            stds = np.sqrt(np.maximum(var, 1e-3))
            if ll - prev_ll < tol * abs(ll):
                break
            prev_ll = ll
        return T, means, stds

    # -------------------------------------------------------------------------
    # CALIBRATION
    # -------------------------------------------------------------------------
    def calibrate(self, hist_bars, bar_seconds):
        """
        Fit transition matrix and emission parameters on historical bars
        ({'t','o','h','l','c'} dicts) of the same size as the live bars.
        Returns the filtered regime of every historical bar.
        """
        if len(hist_bars) < 60:
            raise RuntimeError(f"Only {len(hist_bars)} historical bars - not enough to calibrate")

        # Split into continuous sessions wherever there is a time gap
        max_gap = timedelta(seconds=bar_seconds * 3)
        starts = [0] + [i for i in range(1, len(hist_bars))
                        if hist_bars[i]['t'] - hist_bars[i - 1]['t'] > max_gap]
        seq_bounds = list(zip(starts, starts[1:] + [len(hist_bars)]))

        # Observations: ATR restarts at each session (no previous close across a gap)
        x = np.empty(len(hist_bars))
        flat = 0                                        # Bars whose true range is zero (no trade moved the price)
        for s, e in seq_bounds:
            self.prev_close = None
            self.tr_window.clear()
            for i in range(s, e):
                x[i] = self._observe(hist_bars[i]['h'], hist_bars[i]['l'])
                flat += self.tr_window[-1] == 0
                self.prev_close = hist_bars[i]['c']
        # Live ATR continues from the end of history
        moved = ~np.isnan(x)
        if moved.sum() < 30:
            raise RuntimeError("Almost no price movement in the history - instrument too illiquid "
                               "for this bar size")

        T, means, stds = self._fit(x, seq_bounds)

        # Order states so that 0 = LOW, 1 = MED, 2 = HIGH
        order = np.argsort(means)
        self.emission_means, self.emission_stds = means[order], stds[order]
        self.transition_matrix = T[np.ix_(order, order)]
        self.calibrated = True

        # Run the live filter through history so the belief starts "warm"
        self.log_probs = np.log(np.full(3, 1 / 3))
        regimes = np.array([self._step(v) for v in x])

        # ----- Calibration report (terminal) -----
        typical = np.exp(np.exp(self.emission_means)) - 1          # back to % ATR
        stay = np.diag(self.transition_matrix)
        self.flat_share = flat / len(hist_bars)         # Share of bars with no movement (illiquid / bar too small)
        print(f"Calibrated on {len(hist_bars)} bars ({len(seq_bounds)} sessions), "
              f"bars without movement: {self.flat_share:.0%}")
        for i, name in enumerate(['LOW ', 'MED ', 'HIGH']):
            print(f"  {name} typical ATR {typical[i]*100:.4f}%  "
                  f"stay {stay[i]:.3f} (~{1/(1-stay[i]):.0f} bars)  "
                  f"share of history {np.mean(regimes == i):.0%}")
        return regimes

    # -------------------------------------------------------------------------
    # FILTERING (one Bayes update per closed bar)
    # -------------------------------------------------------------------------
    def _step(self, x):
        # PREDICTION: prior[j] = sum_i T[i,j] * p[i]   (log-sum-exp for stability)
        a = self.log_probs[:, None] + np.log(self.transition_matrix)
        m = a.max(axis=0)
        log_post = m + np.log(np.exp(a - m).sum(axis=0))
        # UPDATE (Bayes): posterior ∝ likelihood × prior - skipped if the bar did not move
        if not np.isnan(x):
            z = (x - self.emission_means) / self.emission_stds
            log_post = log_post - 0.5 * z ** 2 - np.log(self.emission_stds * np.sqrt(2 * np.pi))
        log_post -= log_post.max()
        log_post -= np.log(np.exp(log_post).sum())
        self.log_probs = log_post
        # MAP: most likely regime
        self.current_state = int(np.argmax(log_post))
        return self.current_state

    def get_regime(self, bars):
        """Update the belief with the latest closed bar and label it with its regime."""
        if not bars:
            return self.current_state
        current_bar = bars[-1]
        x = self._observe(current_bar.high, current_bar.low)
        self.prev_close = current_bar.close
        current_bar.regime = self._step(x)
        return current_bar.regime


# =============================================================================
# MAIN DASHBOARD APPLICATION
# =============================================================================
class LiveMarketDashboard:
    """Main application - live market data dashboard with rolling OHLC chart and regime detection."""

    def __init__(self, root):
        self.root = root
        self.root.title("Live Market Data Dashboard")
        self.root.geometry("1200x800")
        self.root.configure(bg='#0d1117')               # Dark background

        # Initialize dark theme styling
        self.style = ttk.Style()
        self.style.theme_use('clam')
        self.configure_dark_theme()

        self.provider = None                            # Active data source
        self.connected = False                          # Source connection status
        self.streaming = False                          # Market data streaming status
        self.symbol = ''                                # Symbol as the source names it
        self.market = 'US (NYSE/Nasdaq)'                # Market of the streaming symbol
        self.tz = ZoneInfo('UTC')                       # Exchange time zone of the streaming symbol
        self.decimals = 2                               # Price decimals (set from price level)
        self.last_price = None

        # Data storage configuration
        self.bar_duration = 5                           # Seconds per OHLC bar (set by the source)
        self.max_bars = 10                              # Maximum bars to display (rolling window)
        self.ohlc_bars = deque(maxlen=self.max_bars)   # Completed bars
        self.current_bar = None                         # Bar currently being built
        self.regime_model = MarkovRegime()             # Volatility regime classifier
        self.lags_ms = deque(maxlen=200)                # Feed lag of the last ticks (exchange time -> here)

        # Thread synchronization
        self.bar_lock = threading.Lock()               # Protect bar data from race conditions
        self.update_thread = None                       # Background thread for bar management
        self.running = False                            # Control flag for loops

        # Build UI and chart
        self.setup_ui()
        self.setup_chart()

    def configure_dark_theme(self):
        # Apply GitHub-inspired dark theme to ttk widgets
        bg_color = '#0d1117'                            # Main background
        fg_color = '#c9d1d9'                            # Text color
        accent_color = '#238636'                        # Button accent (green)
        entry_bg = '#161b22'                            # Input field background

        # Configure each widget type
        self.style.configure('TFrame', background=bg_color)
        self.style.configure('TLabelframe', background=bg_color, foreground=fg_color)
        self.style.configure('TLabelframe.Label', background=bg_color, foreground=fg_color,
                            font=('Segoe UI', 10, 'bold'))
        self.style.configure('TLabel', background=bg_color, foreground=fg_color,
                            font=('Segoe UI', 10))
        self.style.configure('TButton', background=accent_color, foreground='white',
                            font=('Segoe UI', 9, 'bold'), padding=(10, 5))
        self.style.map('TButton',
                      background=[('active', '#2ea043'), ('disabled', '#21262d')])
        self.style.configure('TEntry', fieldbackground=entry_bg, foreground=fg_color,
                            insertcolor=fg_color)
        # Dropdowns (Source / Market) in the same colors as the entry fields
        self.style.configure('TCombobox', fieldbackground=entry_bg, background=entry_bg,
                            foreground=fg_color, arrowcolor=fg_color)
        self.style.map('TCombobox', fieldbackground=[('readonly', entry_bg), ('disabled', '#21262d')],
                      foreground=[('readonly', fg_color)], selectbackground=[('readonly', entry_bg)],
                      selectforeground=[('readonly', fg_color)])
        self.root.option_add('*TCombobox*Listbox.background', entry_bg)
        self.root.option_add('*TCombobox*Listbox.foreground', fg_color)
        self.root.option_add('*TCombobox*Listbox.selectBackground', '#238636')
        self.root.option_add('*TCombobox*Listbox.font', ('JetBrains Mono', 10))
        # Symbol dropdown opens wider than the field, so company names fit
        self.style.configure('Symbol.TCombobox', postoffset=(0, 0, 420, 0))
        # Red accent style for stop/disconnect buttons
        self.style.configure('Accent.TButton', background='#da3633', foreground='white')
        self.style.map('Accent.TButton',
                      background=[('active', '#f85149'), ('disabled', '#21262d')])

    def setup_ui(self):
        # Build the user interface layout
        main_frame = ttk.Frame(self.root, padding="15")
        main_frame.grid(row=0, column=0, sticky='nsew')

        # Configure grid weights for responsive resizing
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(2, weight=1)            # Chart row expands

        # ----- HEADER SECTION -----
        header_frame = ttk.Frame(main_frame)
        header_frame.grid(row=0, column=0, sticky='ew', pady=(0, 15))

        # Application title
        title_label = tk.Label(header_frame, text="◈ LIVE REGIME SWITCHING",
                              font=('JetBrains Mono', 18, 'bold'),
                              bg='#0d1117', fg='#58a6ff')
        title_label.pack(side='left')

        # Connection status indicator (red=disconnected, green=connected, blue=streaming)
        self.status_indicator = tk.Label(header_frame, text="● DISCONNECTED",
                                        font=('Segoe UI', 10, 'bold'),
                                        bg='#0d1117', fg='#f85149')
        self.status_indicator.pack(side='right', padx=10)

        # ----- CONTROL PANEL -----
        control_frame = ttk.LabelFrame(main_frame, text="Control Panel", padding="10")
        control_frame.grid(row=1, column=0, sticky='ew', pady=(0, 15))

        # Connection inputs (data source, market, and host/port for IB)
        conn_section = ttk.Frame(control_frame)
        conn_section.pack(fill='x', pady=(0, 10))

        ttk.Label(conn_section, text="Source:").pack(side='left', padx=(0, 5))
        self.source_var = tk.StringVar(value='Yahoo')
        self.source_box = ttk.Combobox(conn_section, textvariable=self.source_var, state='readonly',
                                       values=list(PROVIDERS), width=24)
        self.source_box.pack(side='left', padx=(0, 15))
        self.source_box.bind('<<ComboboxSelected>>', self.on_source_changed)

        ttk.Label(conn_section, text="Market:").pack(side='left', padx=(0, 5))
        self.market_var = tk.StringVar(value='US (NYSE/Nasdaq)')
        self.market_box = ttk.Combobox(conn_section, textvariable=self.market_var, state='readonly',
                                       values=list(MARKETS), width=20)
        self.market_box.pack(side='left', padx=(0, 15))
        self.market_box.bind('<<ComboboxSelected>>', self.on_market_changed)

        # Host/Port only matter for Interactive Brokers - shown when IB is selected
        self.host_label = ttk.Label(conn_section, text="Host:")
        self.host_var = tk.StringVar(value="127.0.0.1") # TWS default host
        self.host_entry = ttk.Entry(conn_section, textvariable=self.host_var, width=12)
        self.port_label = ttk.Label(conn_section, text="Port:")
        self.port_var = tk.StringVar(value="7497")      # 7497=paper, 7496=live
        self.port_entry = ttk.Entry(conn_section, textvariable=self.port_var, width=8)

        # Connect/Disconnect buttons
        self.connect_btn = ttk.Button(conn_section, text="Connect", command=self.connect_source)
        self.connect_btn.pack(side='left', padx=(0, 5))

        self.disconnect_btn = ttk.Button(conn_section, text="Disconnect",
                                         command=self.disconnect_source, state='disabled',
                                         style='Accent.TButton')
        self.disconnect_btn.pack(side='left')

        # Visual separator between connection and data sections
        sep = ttk.Separator(control_frame, orient='horizontal')
        sep.pack(fill='x', pady=10)

        # ----- DATA STREAMING SECTION -----
        data_section = ttk.Frame(control_frame)
        data_section.pack(fill='x')

        # Symbol field: type a ticker, OR type a company name + Enter to search all markets,
        # OR open the arrow to browse the selected market (most traded first)
        ttk.Label(data_section, text="Symbol:").pack(side='left', padx=(0, 5))
        self.symbol_var = tk.StringVar(value="AAPL")
        self.symbol_box = ttk.Combobox(data_section, textvariable=self.symbol_var, width=12,
                                       font=('JetBrains Mono', 11), style='Symbol.TCombobox',
                                       postcommand=self.fill_symbol_list)
        self.symbol_box.pack(side='left', padx=(0, 15))
        self.symbol_box.bind('<Return>', self.search_symbols)
        self.symbol_box.bind('<<ComboboxSelected>>', self.on_symbol_selected)
        self.shown_rows = []                            # Rows currently in the dropdown
        self.showing_search = False                     # Dropdown holds search results (not the market list)

        # Bar size: the choices depend on the source (Yahoo from 1m, Binance / IB from 1s)
        ttk.Label(data_section, text="Bar:").pack(side='left', padx=(0, 5))
        self.bar_var = tk.StringVar()
        self.bar_box = ttk.Combobox(data_section, textvariable=self.bar_var, state='readonly', width=5)
        self.bar_box.pack(side='left', padx=(0, 15))
        self.bar_box.bind('<<ComboboxSelected>>', self.on_bar_changed)

        # Start/Stop stream button
        self.stream_btn = ttk.Button(data_section, text="▶ Start Stream",
                                     command=self.toggle_stream, state='disabled')
        self.stream_btn.pack(side='left', padx=(0, 5))

        # Recalibrate regime model button
        self.recal_btn = ttk.Button(data_section, text="⟳ Recalibrate",
                                    command=self.recalibrate_model, state='disabled')
        self.recal_btn.pack(side='left', padx=(0, 15))

        # Hint for the symbol field
        tk.Label(data_section, text="name + Enter = search  ·  ▾ = list",
                 font=('Segoe UI', 9), bg='#0d1117', fg='#6e7681').pack(side='left')

        # Live price display (right-aligned)
        price_frame = ttk.Frame(data_section)
        price_frame.pack(side='right')

        ttk.Label(price_frame, text="Last Price:",
                 font=('Segoe UI', 10)).pack(side='left', padx=(0, 5))
        self.price_label = tk.Label(price_frame, text="---.--",
                                   font=('JetBrains Mono', 16, 'bold'),
                                   bg='#0d1117', fg='#7ee787')
        self.price_label.pack(side='left')

        # ----- CHART FRAME -----
        self.chart_frame = ttk.LabelFrame(main_frame, text="Live OHLC with Markov Regime (1m Bars)", padding="10")
        self.chart_frame.grid(row=2, column=0, sticky='nsew')
        self.chart_frame.columnconfigure(0, weight=1)
        self.chart_frame.rowconfigure(0, weight=1)

        self.chart_container = ttk.Frame(self.chart_frame)
        self.chart_container.grid(row=0, column=0, sticky='nsew')
        self.chart_container.columnconfigure(0, weight=1)
        self.chart_container.rowconfigure(0, weight=1)

        # ----- STATISTICS BAR -----
        stats_frame = ttk.Frame(main_frame)
        stats_frame.grid(row=3, column=0, sticky='ew', pady=(10, 0))

        # Create stat labels: Bars count, High, Low, Current Regime, Ticks per bar
        self.stats_labels = {}
        stats = [('Bars', '0'), ('High', '--'), ('Low', '--'), ('Regime', '--'), ('Ticks/Bar', '0'),
                 ('Feed lag', '--')]                    # Feed lag: exchange timestamp -> this PC (median)

        for i, (name, val) in enumerate(stats):
            frame = ttk.Frame(stats_frame)
            frame.pack(side='left', padx=15)
            ttk.Label(frame, text=f"{name}:", font=('Segoe UI', 9)).pack(side='left')
            label = tk.Label(frame, text=val, font=('JetBrains Mono', 10, 'bold'),
                           bg='#0d1117', fg='#8b949e')
            label.pack(side='left', padx=(5, 0))
            self.stats_labels[name] = label

        self.on_source_changed()                        # Show/hide Host/Port for the default source
        self.prefetch_symbol_list()

    def setup_chart(self):
        # Initialize matplotlib figure with dark theme
        plt.style.use('dark_background')

        # Create figure and axis (Figure() instead of plt.subplots(): pyplot would also open
        # its own hidden window, which kept the program alive after closing the dashboard)
        self.fig = Figure(figsize=(12, 6), facecolor='#0d1117')
        self.ax = self.fig.add_subplot()
        self.ax.set_facecolor('#161b22')

        # Style axis spines (borders) and ticks
        self.ax.tick_params(colors='#8b949e', labelsize=9)
        self.ax.spines['bottom'].set_color('#30363d')
        self.ax.spines['top'].set_color('#30363d')
        self.ax.spines['left'].set_color('#30363d')
        self.ax.spines['right'].set_color('#30363d')
        self.ax.grid(True, alpha=0.2, color='#30363d', linestyle='--')

        # Set axis labels and initial title
        self.ax.set_xlabel('Time', color='#8b949e', fontsize=10)
        self.ax.set_ylabel('Price', color='#8b949e', fontsize=10)
        self.ax.set_title('Waiting for data...', color='#c9d1d9', fontsize=12, fontweight='bold')

        # Embed matplotlib canvas in tkinter
        self.canvas = FigureCanvasTkAgg(self.fig, self.chart_container)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky='nsew')

        self.fig.tight_layout()
        self.canvas.draw()

    # -------------------------------------------------------------------------
    # SOURCE / MARKET SELECTION
    # -------------------------------------------------------------------------
    def on_source_changed(self, event=None):
        # Host/Port only for Interactive Brokers
        widgets = [self.host_label, self.host_entry, self.port_label, self.port_entry]
        if PROVIDERS[self.source_var.get()].needs_host:
            for w, pad in zip(widgets, [(0, 5), (0, 15), (0, 5), (0, 15)]):
                w.pack(side='left', padx=pad, before=self.connect_btn)
        else:
            for w in widgets:
                w.pack_forget()
        # Binance only lists crypto
        if self.source_var.get().startswith('Binance'):
            self.market_var.set('Crypto')
            if self.symbol_var.get().upper() in ('', 'AAPL'):
                self.symbol_var.set('BTCUSDT')
        # Bar sizes this source can deliver; keep the current choice if it still exists
        provider = PROVIDERS[self.source_var.get()]
        labels = [BAR_SIZES[b] for b in provider.bar_options]
        self.bar_box.config(values=labels)
        if self.bar_var.get() not in labels:
            self.bar_var.set(BAR_SIZES[provider.bar_seconds])
        self.on_bar_changed()

    def on_bar_changed(self, event=None):
        bar = next(b for b, label in BAR_SIZES.items() if label == self.bar_var.get())
        self.bar_duration = bar
        self.chart_frame.config(text=f"Live OHLC with Markov Regime ({self._bar_label(bar)} Bars)")

    def on_market_changed(self, event=None):
        self.showing_search = False
        self.prefetch_symbol_list()
        if self.connected:                              # Source is fixed while connected
            return
        # Crypto is real-time for free on Binance; everything else defaults to Yahoo
        if self.market_var.get() == 'Crypto' and self.source_var.get() == 'Yahoo':
            self.source_var.set('Binance')
            self.on_source_changed()
        elif self.market_var.get() != 'Crypto' and self.source_var.get().startswith('Binance'):
            self.source_var.set('Yahoo')
            self.on_source_changed()

    # -------------------------------------------------------------------------
    # SYMBOL LIST / SEARCH
    # -------------------------------------------------------------------------
    @staticmethod
    def _row_text(row, with_market=False):
        sym, name, market = row
        text = f"{sym:<11} {name[:40]}"
        return f"{text:<53} {market}" if with_market else text

    def prefetch_symbol_list(self):
        # Load the selected market's list in the background so the dropdown opens instantly
        market = self.market_var.get()
        threading.Thread(target=lambda: self._safe(symbol_list, market), daemon=True).start()

    @staticmethod
    def _safe(fn, *args):
        try:
            return fn(*args)
        except Exception as e:
            print(f"Symbol list error: {e}")
            return []

    def fill_symbol_list(self):
        # Called just before the dropdown opens
        if self.showing_search:
            return
        market = self.market_var.get()
        if market in _symbol_cache:
            self.shown_rows = _symbol_cache[market]
            values = [self._row_text(r) for r in self.shown_rows] or ['(no list for this market - type a name + Enter)']
        else:
            self.shown_rows = []
            values = ['loading list...']

            def load():
                self._safe(symbol_list, market)
                self.root.after(0, lambda: self._repost_if_open(market))
            threading.Thread(target=load, daemon=True).start()
        self.symbol_box.config(values=values)

    def _repost_if_open(self, market):
        if market == self.market_var.get() and not self.showing_search:
            self.fill_symbol_list()
            self._post_dropdown()

    def _post_dropdown(self):
        try:
            self.symbol_box.tk.call('ttk::combobox::Post', self.symbol_box)
        except tk.TclError:
            pass

    def search_symbols(self, event=None):
        # Enter in the symbol field: search Yahoo for the text (name or ticker, any market)
        text = self.symbol_var.get().strip()
        if len(text) < 2:
            return

        def worker():
            rows = self._safe(symbol_search, text)
            self.root.after(0, lambda: self._show_search(rows, text))
        threading.Thread(target=worker, daemon=True).start()

    def _show_search(self, rows, text):
        self.showing_search = True
        self.shown_rows = rows
        values = [self._row_text(r, with_market=True) for r in rows] or [f'nothing found for "{text}"']
        self.symbol_box.config(values=values)
        self._post_dropdown()

    def on_symbol_selected(self, event=None):
        # A row was picked: keep only the symbol and switch to its market
        idx = self.symbol_box.current()
        if idx < 0 or idx >= len(self.shown_rows):
            self.symbol_var.set('')
            return
        symbol, name, market = self.shown_rows[idx]
        self.showing_search = False
        if self.connected and self.source_var.get().startswith('Binance') and market != 'Crypto':
            messagebox.showerror("Error", f"{symbol} is not on Binance.\n"
                                          "Disconnect and choose Source: Yahoo.")
            self.symbol_var.set('')
            return
        if self.source_var.get().startswith('Binance') and symbol.endswith('-USD'):
            symbol = symbol[:-4] + 'USDT'               # BTC-USD -> BTCUSDT on Binance
        self.symbol_var.set(symbol)
        if not self.streaming:
            self.market_var.set(market)
            self.on_market_changed()
        self.symbol_box.icursor('end')

    @staticmethod
    def _bar_label(seconds):
        return BAR_SIZES.get(seconds, f"{seconds}s")

    # -------------------------------------------------------------------------
    # CONNECTION
    # -------------------------------------------------------------------------
    def connect_source(self):
        # Create the provider and connect in a background thread (GUI never freezes)
        name = self.source_var.get()
        self.connect_btn.config(state='disabled')
        self.status_indicator.config(text="● CONNECTING...", fg='#d29922')

        def worker():
            try:
                provider = PROVIDERS[name]()
                provider.connect(self.host_var.get(), self.port_var.get())
                self.root.after(0, lambda: self._on_connected(provider))
            except ImportError as e:
                err = (f"The library for {name} is not installed ({e.name}).\n"
                       f"See the comment above its class in regime_desk.py.")
                self.root.after(0, lambda: self._on_connect_failed(err))
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda: self._on_connect_failed(err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_connected(self, provider):
        self.provider = provider
        self.connected = True
        self.connect_btn.config(state='disabled')
        self.disconnect_btn.config(state='normal')
        self.stream_btn.config(state='normal')
        self.source_box.config(state='disabled')        # Source fixed while connected
        self.status_indicator.config(text="● CONNECTED", fg='#7ee787')

    def _on_connect_failed(self, err):
        self.connect_btn.config(state='normal')
        self.status_indicator.config(text="● DISCONNECTED", fg='#f85149')
        messagebox.showerror("Error", f"Connection error: {err}")

    def disconnect_source(self):
        # Clean disconnect from the data source
        try:
            if self.streaming:
                self.stop_stream()
            if self.provider:
                self.provider.disconnect()
        except Exception as e:
            print(f"Disconnect error: {e}")
        self.provider = None
        self.connected = False
        # Reset UI to disconnected state
        self.connect_btn.config(state='normal')
        self.disconnect_btn.config(state='disabled')
        self.stream_btn.config(state='disabled')
        self.source_box.config(state='readonly')
        self.status_indicator.config(text="● DISCONNECTED", fg='#f85149')

    # -------------------------------------------------------------------------
    # STREAMING
    # -------------------------------------------------------------------------
    def toggle_stream(self):
        # Toggle between starting and stopping market data stream
        if not self.streaming:
            self.start_stream()
        else:
            self.stop_stream()

    def start_stream(self):
        # 1) resolve symbol  2) download history + calibrate (background)  3) go live
        if not self.connected:
            return
        raw = self.symbol_var.get().strip()
        if not raw:
            messagebox.showerror("Error", "Please enter a symbol")
            return

        market = self.market_var.get()
        symbol = self.provider.resolve(raw, market)
        if isinstance(self.provider, YahooProvider):    # AIR.PA typed with market 'US' -> Paris
            market = market_from_yahoo_symbol(symbol, market)
            self.market_var.set(market)

        self.symbol, self.market = symbol, market
        self.tz = ZoneInfo(MARKETS[market]['tz'])
        self.symbol_var.set(symbol)
        self.provider.bar_seconds = self.bar_duration   # Bar size from the Bar dropdown
        self.stream_btn.config(state='disabled')
        self.market_box.config(state='disabled')
        self.bar_box.config(state='disabled')           # Bar size fixed while streaming
        self.status_indicator.config(text=f"● CALIBRATING {symbol}...", fg='#d29922')

        def worker():
            sym, mkt = symbol, market
            try:
                try:
                    hist = self.provider.history(sym, mkt)
                except Exception:
                    # Bare ticker typed with the wrong market selected (ETE while on 'US')?
                    # Look the ticker up in every market and take the exact match.
                    if not isinstance(self.provider, YahooProvider) or '.' in raw:
                        raise
                    rows = self._safe(symbol_search, raw)
                    alt = next((r for r in rows if r[0].split('.')[0].upper() == raw.upper()), None)
                    if alt is None:
                        raise
                    sym, mkt = alt[0], alt[2]
                    print(f"{raw} not found in {market} - using {sym} ({mkt})")
                    hist = self.provider.history(sym, mkt)
                hist = hist[-MAX_CALIBRATION_BARS:]
                model = MarkovRegime()
                regimes = model.calibrate(hist, self.provider.bar_seconds)
                self.root.after(0, lambda: self._begin_stream(hist, regimes, model, sym, mkt))
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda: self._stream_failed(err))

        threading.Thread(target=worker, daemon=True).start()

    def _stream_failed(self, err):
        self.stream_btn.config(state='normal')
        self.market_box.config(state='readonly')
        self.bar_box.config(state='readonly')
        self.status_indicator.config(text="● CONNECTED", fg='#7ee787')
        messagebox.showerror("Error", err)

    def _begin_stream(self, hist, regimes, model, symbol, market):
        # Final symbol / market (may have been corrected by the lookup in start_stream)
        self.symbol, self.market = symbol, market
        self.symbol_var.set(symbol)
        self.market_var.set(market)
        # Exchange time zone; for 'Other' markets take it from the data itself
        self.tz = hist[-1]['t'].tzinfo if market == 'Other (Yahoo)' else ZoneInfo(MARKETS[market]['tz'])

        # Preload the last bars of history (already labelled) so the chart is not empty
        with self.bar_lock:
            self.ohlc_bars.clear()
            for d, r in list(zip(hist, regimes))[-self.max_bars:]:
                bar = OHLCBar.from_dict(d, self.tz)
                bar.regime = int(r)
                self.ohlc_bars.append(bar)
            self.current_bar = None
            self.regime_model = model
            self.lags_ms.clear()
            self.last_price = hist[-1]['c']
            self.decimals = self._decimals_for(self.last_price)

        self.provider.subscribe(self.symbol, self.market, self.on_tick_data, self.on_bar_data)

        # Update state and UI
        self.streaming = True
        self.running = True
        self.stream_btn.config(text="■ Stop Stream", style='Accent.TButton', state='normal')
        self.recal_btn.config(state='normal')
        delay = self.provider.delay_minutes(self.market)
        note = f" · DELAYED ~{delay}m" if delay else ""
        if model.flat_share > 0.5:                      # Illiquid for this bar size: most bars do not move
            note += f" · {model.flat_share:.0%} FLAT BARS - try a larger Bar"
        self.status_indicator.config(text=f"● STREAMING {self.symbol}{note}", fg='#58a6ff')
        self.chart_frame.config(
            text=f"Live OHLC with Markov Regime ({self._bar_label(self.bar_duration)} Bars)")

        # Tick sources: background thread closes bars on time. Bar sources deliver closed bars.
        if self.provider.mode == 'ticks':
            self.update_thread = threading.Thread(target=self.bar_manager_loop, daemon=True)
            self.update_thread.start()

        # Start chart refresh loop
        self.update_chart_loop()

    def stop_stream(self):
        # Stop market data streaming and cleanup
        self.running = False
        self.streaming = False
        try:
            self.provider.unsubscribe()
        except Exception:
            pass

        # Reset UI to connected (not streaming) state
        self.stream_btn.config(text="▶ Start Stream", style='TButton', state='normal')
        self.recal_btn.config(state='disabled')
        self.market_box.config(state='readonly')
        self.bar_box.config(state='readonly')
        self.status_indicator.config(text="● CONNECTED", fg='#7ee787')

    def recalibrate_model(self):
        # Fetch fresh history and refit the model in the background; swap it in when ready
        if not self.streaming:
            return
        self.recal_btn.config(state='disabled')
        symbol, market = self.symbol, self.market

        def worker():
            try:
                hist = self.provider.history(symbol, market)[-MAX_CALIBRATION_BARS:]
                model = MarkovRegime()
                model.calibrate(hist, self.provider.bar_seconds)
                with self.bar_lock:
                    self.regime_model = model
                print(f"Recalibrated with {len(hist)} bars")
            except Exception as e:
                print(f"Recalibration failed: {e}")
            self.root.after(0, lambda: self.recal_btn.config(state='normal' if self.streaming else 'disabled'))

        threading.Thread(target=worker, daemon=True).start()

    # -------------------------------------------------------------------------
    # DATA CALLBACKS (called from provider threads - only touch data under lock)
    # -------------------------------------------------------------------------
    def on_tick_data(self, price, timestamp):
        # Tick sources: add tick to the bar its timestamp belongs to.
        # Bars sit on the clock grid (5s bars at :00, :05, ...; 5m bars at 10:00, 10:05, ...),
        # the same grid as the history the model was calibrated on.
        if price <= 0 or not self.running:
            return
        with self.bar_lock:
            self.last_price = price
            if self.provider is not None and self.provider.exchange_time:
                self.lags_ms.append((datetime.now(timezone.utc) - timestamp).total_seconds() * 1000)
            start = self._bar_start(timestamp)
            if self.current_bar is None:
                self.current_bar = OHLCBar(start, price)
                return
            self._roll_bars(start)                      # New bar period? close the old bar(s) first
            if self.current_bar.timestamp == start and self.current_bar.tick_count == 0:
                # First trade of a bar that was opened by the clock: it sets the real open
                self.current_bar.open = self.current_bar.high = self.current_bar.low = price
                self.current_bar.close, self.current_bar.tick_count = price, 1
            else:
                self.current_bar.update(price)          # (A late tick of an already closed bar lands here too)

    def _bar_start(self, ts):
        # Start of the bar period that contains time ts, in exchange time
        epoch = int(ts.timestamp() // self.bar_duration) * self.bar_duration
        return datetime.fromtimestamp(epoch, self.tz)

    def _roll_bars(self, start):
        # Close the forming bar and every empty period after it until the bar at 'start' is open.
        # (call with bar_lock held) Empty periods become flat bars: time passes in the Markov chain.
        step = timedelta(seconds=self.bar_duration)
        while self.current_bar.timestamp < start:
            self.ohlc_bars.append(self.current_bar)
            # Determine regime using Markov filtering (transition probs + emission likelihood)
            self.regime_model.get_regime(list(self.ohlc_bars))
            # New bar opens at the last close; tick_count 0 = no trade in it yet
            self.current_bar = OHLCBar(self.current_bar.timestamp + step, self.current_bar.close)
            self.current_bar.tick_count = 0

    def on_bar_data(self, bar_dict, complete):
        # Bar sources: a closed bar goes to the chart and the filter; an open one is the preview
        if not self.running:
            return
        with self.bar_lock:
            bar = OHLCBar.from_dict(bar_dict, self.tz)
            self.last_price = bar.close
            if complete:
                self.ohlc_bars.append(bar)
                self.regime_model.get_regime(list(self.ohlc_bars))
                if self.current_bar is not None and self.current_bar.timestamp <= bar.timestamp:
                    self.current_bar = None
            else:
                self.current_bar = bar

    def bar_manager_loop(self):
        # Background thread that closes bars when their time period is over, even with no trades
        grace = 0.3                                     # Seconds to wait for late ticks of the old bar
        while self.running:
            time.sleep(0.05)                            # Check every 50ms
            now = datetime.now(timezone.utc) - timedelta(seconds=grace)
            with self.bar_lock:
                if self.current_bar is not None:
                    self._roll_bars(self._bar_start(now))

    # -------------------------------------------------------------------------
    # CHART
    # -------------------------------------------------------------------------
    @staticmethod
    def _decimals_for(price):
        # Enough decimals for the price level: 187.23 / 1.7425 / 1.08432 / 0.000012
        if price >= 100:
            return 2
        if price >= 10:
            return 3
        if price >= 0.5:
            return 5 if price < 3 else 4
        return max(6, int(-np.floor(np.log10(price))) + 4)

    def update_chart_loop(self):
        # Periodic chart refresh loop (runs on main thread via after())
        if not self.running:
            return
        self.draw_ohlc_chart()
        self.update_stats()
        # Schedule next update in 200ms, save ID for cleanup on close
        self._after_id = self.root.after(200, self.update_chart_loop)

    def draw_ohlc_chart(self):
        # Render the candlestick chart with regime background colors
        self.ax.clear()

        # Get thread-safe copy of bar data
        with self.bar_lock:
            bars = list(self.ohlc_bars)
            current = self.current_bar
            model = self.regime_model

        # Include the currently forming bar in display
        if current is not None:
            bars = bars + [current]

        # Show placeholder if no data yet
        if not bars:
            self.ax.set_facecolor('#161b22')
            self.ax.set_title('Waiting for data...', color='#c9d1d9', fontsize=12, fontweight='bold')
            self.ax.grid(True, alpha=0.2, color='#30363d', linestyle='--')
            self.canvas.draw_idle()
            return

        # Calculate price range for y-axis with padding
        all_prices = [bar.low for bar in bars] + [bar.high for bar in bars]
        price_min, price_max = min(all_prices), max(all_prices)
        price_range = price_max - price_min
        padding = max(price_range * 0.1, price_max * 1e-4)
        y_min, y_max = price_min - padding, price_max + padding

        # Assign current regime to the forming bar (preview - actual regime determined when bar completes)
        # Note: Don't call get_regime here as it would corrupt the Markov state
        if current is not None:
            current.regime = model.current_state

        width = 0.6                                     # Candlestick body width
        min_body = price_max * 2e-5                     # Doji height scales with price level
        for i, bar in enumerate(bars):
            # Draw regime background rectangle spanning full height
            bg = Rectangle((i - 0.5, y_min), 1, y_max - y_min,
                          facecolor=model.bg_colors[bar.regime], alpha=0.4, zorder=0)
            self.ax.add_patch(bg)

            # Determine candlestick color: green=bullish (close>=open), red=bearish
            color, edge_color = ('#3fb950', '#7ee787') if bar.close >= bar.open else ('#f85149', '#ff7b72')
            body_bottom, body_height = min(bar.open, bar.close), max(abs(bar.close - bar.open), min_body)

            # Draw candlestick body
            rect = Rectangle((i - width/2, body_bottom), width, body_height,
                            facecolor=color, edgecolor=edge_color, linewidth=1.5, alpha=0.9, zorder=2)
            self.ax.add_patch(rect)

            # Draw lower wick (low to body bottom)
            self.ax.plot([i, i], [bar.low, body_bottom], color=edge_color, linewidth=1.5, zorder=1)
            # Draw upper wick (body top to high)
            self.ax.plot([i, i], [body_bottom + body_height, bar.high], color=edge_color, linewidth=1.5, zorder=1)

            # Highlight current forming bar with vertical dotted line
            if i == len(bars) - 1 and current is not None:
                self.ax.axvline(x=i, color='#58a6ff', alpha=0.3, linestyle=':', linewidth=2)

        # Configure axes appearance
        self.ax.set_facecolor('#161b22')

        # Set x-axis labels to bar timestamps (exchange time)
        fmt = '%H:%M:%S' if self.bar_duration < 60 else ('%H:%M' if self.bar_duration < 3600 else '%a %H:%M')
        x_labels = [bar.timestamp.strftime(fmt) for bar in bars]
        self.ax.set_xticks(range(len(bars)))
        self.ax.set_xticklabels(x_labels, rotation=45, ha='right', fontsize=8)
        self.ax.set_ylim(y_min, y_max)
        self.ax.set_xlim(-0.5, max(self.max_bars - 0.5, len(bars) - 0.5))
        # Format y-axis with as many decimals as the price level needs (not scientific notation)
        dec = self.decimals
        self.ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{x:.{dec}f}'))

        # Apply axis styling
        self.ax.tick_params(colors='#8b949e', labelsize=9)
        self.ax.spines['bottom'].set_color('#30363d')
        self.ax.spines['top'].set_color('#30363d')
        self.ax.spines['left'].set_color('#30363d')
        self.ax.spines['right'].set_color('#30363d')
        self.ax.grid(True, alpha=0.2, color='#30363d', linestyle='--')

        self.ax.set_xlabel(f'Time ({self.tz})', color='#8b949e', fontsize=10)
        ccy = MARKETS[self.market]['ccy']
        self.ax.set_ylabel(f'Price ({ccy})' if ccy else 'Price', color='#8b949e', fontsize=10)

        # Set title showing symbol, current regime, and bar count
        regime_names = ['LOW', 'MED', 'HIGH']
        curr_regime = regime_names[bars[-1].regime] if bars else 'N/A'
        closed = '' if market_is_open(self.market) else ' | MARKET CLOSED'
        self.ax.set_title(f'{self.symbol} - Regime: {curr_regime} | {len(bars)}/{self.max_bars} bars{closed}',
                         color='#c9d1d9', fontsize=12, fontweight='bold')

        self.fig.tight_layout()
        self.canvas.draw_idle()                         # Non-blocking redraw

    def update_stats(self):
        # Update the statistics bar with current values
        with self.bar_lock:
            bars = list(self.ohlc_bars)
            current = self.current_bar
            last_price = self.last_price
            lags = list(self.lags_ms)

        # Feed lag: median of the last ticks (only sources that send the exchange's own timestamp)
        if lags:
            lag = float(np.median(lags))
            color = '#3fb950' if lag < 100 else ('#d29922' if lag < 500 else '#f85149')
            self.stats_labels['Feed lag'].config(text=f"{lag:.0f} ms", fg=color)
        else:
            self.stats_labels['Feed lag'].config(text='--', fg='#8b949e')

        # Price label refreshed here (5x per second) instead of once per tick:
        # a busy crypto stream sends hundreds of ticks per second
        if last_price is not None:
            self.price_label.config(text=f"{last_price:.{self.decimals}f}")

        if current:
            bars = bars + [current]

        if not bars:
            return

        # Update bar count
        self.stats_labels['Bars'].config(text=str(len(bars)))

        # Update session high/low
        all_highs = [b.high for b in bars]
        all_lows = [b.low for b in bars]
        self.stats_labels['High'].config(text=f"{max(all_highs):.{self.decimals}f}")
        self.stats_labels['Low'].config(text=f"{min(all_lows):.{self.decimals}f}")

        # Update regime display with color coding
        regime_names = ['LOW', 'MED', 'HIGH']
        regime_colors = ['#3fb950', '#d29922', '#f85149']
        curr_regime = bars[-1].regime if bars else 0
        self.stats_labels['Regime'].config(text=regime_names[curr_regime], fg=regime_colors[curr_regime])

        # Update ticks per bar for current forming bar ('--' when the source sends ready-made bars)
        if current:
            ticks = self.provider is not None and self.provider.mode == 'ticks'
            self.stats_labels['Ticks/Bar'].config(text=str(current.tick_count) if ticks else '--')

    def on_closing(self):
        # Clean shutdown when window is closed
        self.running = False
        # Cancel scheduled chart updates to prevent errors
        if hasattr(self, '_after_id'):
            self.root.after_cancel(self._after_id)
        # Stop the feed and disconnect
        if self.provider is not None:
            try:
                self.provider.unsubscribe()
                self.provider.disconnect()
            except Exception:
                pass
        self.root.destroy()


# =============================================================================
# APPLICATION ENTRY POINT
# =============================================================================
def main():
    root = tk.Tk(className="RegimeDesk")                # Class name lets the menu/dock match the window
    here = os.path.dirname(os.path.abspath(__file__))
    icons = [os.path.join(here, "icons", f"regime_desk_{s}.png") for s in (256, 128, 64, 48, 32, 16)]
    icons = [tk.PhotoImage(file=p) for p in icons if os.path.exists(p)]
    if icons:                                           # Window / dock icon, one sharp image per size
        root.iconphoto(True, *icons)
        root._icons = icons                             # Keep references so Tk doesn't drop them
    app = LiveMarketDashboard(root)
    # Register clean shutdown handler
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()


if __name__ == "__main__":
    main()
