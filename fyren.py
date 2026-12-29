"""Börsfyren: rankar svenska aktier. Data: Yahoo Finance (inofficiellt). Inte finansiell rådgivning."""
import bisect, json, math, random, statistics as st_, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

AKTIER = """VOLV-B ERIC-B INVE-B ATCO-A SEB-A SWED-A SHB-A HM-B ASSA-B SAND
HEXA-B ESSITY-B TELIA EVO ABB AZN SAAB-B BOL NIBE-B ALFA""".split()
INDEX = "^OMX"   # OMXS30

def hamta(symbol, period):
    """Returnerar (datum, kurser). Sista kursen är den senaste noteringen."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range={period}&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as svar:
        r = json.load(svar)["chart"]["result"][0]
    meta, ind = r["meta"], r["indicators"]
    priser = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
    offset = meta.get("gmtoffset", 0)
    dag = lambda t: datetime.fromtimestamp(t + offset, timezone.utc).date()
    serie = {dag(t): p for t, p in zip(r["timestamp"], priser) if p}
    if meta.get("regularMarketPrice") and meta.get("regularMarketTime"):
        serie[dag(meta["regularMarketTime"])] = meta["regularMarketPrice"]
    d = sorted(serie)
    return d, [serie[x] for x in d]

def demodata(symbol, period):
    rnd = random.Random(symbol)
    d, p, x, dag = [], [], 100.0, date.today() - timedelta(days=1825)
    drift = rnd.uniform(-0.0003, 0.0008)
    while dag <= date.today():
        if dag.weekday() < 5:
            x *= math.exp(rnd.gauss(drift, 0.016))
            d.append(dag); p.append(x)
        dag += timedelta(days=1)
    return d, p

def rsi(p, n=14):
    diff = [b - a for a, b in zip(p[-n-1:], p[-n:])]
    upp, ner = sum(x for x in diff if x > 0), -sum(x for x in diff if x < 0)
    return 50.0 if upp + ner == 0 else 100 * upp / (upp + ner)

def utvardera(p, ix):
    """Poäng i 'bondeenheter': plus = stark aktie, minus = svag."""
    if len(p) < 201 or len(ix) < 127:
        return None
    nu = p[-1]
    sma50, sma200 = st_.fmean(p[-50:]), st_.fmean(p[-200:])
    mot_index = (nu / p[-127]) - (ix[-1] / ix[-127])
    avk = [p[i] / p[i-1] - 1 for i in range(len(p) - 60, len(p))]
    vol = st_.stdev(avk) * math.sqrt(252)
    r = rsi(p)
    delar = {
        "trend":    max(-1.5, min(1.5, (nu / sma200 - 1) * 8)) + (0.5 if sma50 > sma200 else -0.5),
        "momentum": max(-2.0, min(2.0, (nu / p[-64] - 1) * 6)),
        "mot index": max(-1.5, min(1.5, mot_index * 6)),
        "RSI":      -(r - 70) / 20 if r > 70 else (30 - r) / 40 if r < 30 else 0.0,
        "risk":     -max(0.0, vol - 0.25) * 3,
    }
    return sum(delar.values()), delar, r, vol

def omdome(s):
    if s >= 2.0:  return "KÖPLÄGE !"
    if s >= 0.75: return "fördel"
    if s > -0.75: return "jämnt"
    if s > -2.0:  return "svag"
    return "UNDVIK ??"

@st.cache_data(ttl=60, show_spinner="Hämtar kurser...")
def ladda(period, demo):
    kalla = demodata if demo else hamta
    def en(namn):
        try:
            return namn, kalla(namn if namn == INDEX else namn + ".ST", period), None
        except Exception as e:
            return namn, None, str(e)
    with ThreadPoolExecutor(5) as pool:
        svar = list(pool.map(en, AKTIER + [INDEX]))
    data = {n: v for n, v, _ in svar if v}
    if INDEX not in data:
        fel = next(f for n, _, f in svar if n == INDEX)
        raise RuntimeError(f"Kunde inte hämta kurser: {fel}")
    return data

def backtest(data, topp=5, steg=21, avgift=0.002):
    data = dict(data)
    idag, ip = data.pop(INDEX)
    bot, alla, index, innehav = 1.0, 1.0, 1.0, set()
    start = None
    for i in range(252, len(idag) - steg, steg):
        nu, sen = idag[i], idag[i + steg]
        kand = []
        for namn, (d, p) in data.items():
            a, b = bisect.bisect_right(d, nu), bisect.bisect_right(d, sen)
            u = utvardera(p[:a], ip[:i + 1])     # bara data som fanns då
            if u:
                kand.append((u[0], namn, p[b - 1] / p[a - 1] - 1))
        if len(kand) < topp:
            continue
        start = start or nu
        kand.sort(reverse=True)
        valda = {k[1] for k in kand[:topp]}
        byte = len(valda - innehav) / topp
        sida = 1 if not innehav else 2          # sälj + köp vid byte
        bot *= (1 + st_.fmean(k[2] for k in kand[:topp])) * (1 - avgift * byte * sida)
        alla *= 1 + st_.fmean(k[2] for k in kand)
        index *= ip[i + steg] / ip[i]
        innehav, slut = valda, sen
    if not start:
        return None
    return start, slut, bot - 1, alla - 1, index - 1

st.set_page_config(page_title="Börsfyren", page_icon="🗼", layout="wide")
st.title("🗼 Börsfyren")

demo = st.sidebar.toggle("Demodata (påhittad)", False)

if st.button("Uppdatera"):
    st.cache_data.clear()

try:
    data = ladda("2y", demo)
except RuntimeError as e:
    st.error(str(e))
    st.stop()

ix = data[INDEX][1]
rader, detaljer = [], {}
for namn, (d, p) in data.items():
    if namn == INDEX:
        continue
    u = utvardera(p, ix)
    if not u:
        continue
    rader.append({"Aktie": namn, "Eval": round(u[0], 1), "Omdöme": omdome(u[0]),
                  "Kurs": round(p[-1], 2), "Idag %": round((p[-1] / p[-2] - 1) * 100, 1),
                  "Datum": str(d[-1])})
    detaljer[namn] = (d, p, u)

if not rader:
    st.error("Ingen aktie hade tillräckligt med data.")
    st.stop()

tabell = pd.DataFrame(rader).sort_values("Eval", ascending=False)
if demo:
    st.warning("Demodata: kurserna är påhittade.")
bast = tabell.iloc[0]
ix_idag = (ix[-1] / ix[-2] - 1) * 100

k1, k2 = st.columns(2)
k1.metric("OMXS30", f"{ix[-1]:,.0f}".replace(",", " "), f"{ix_idag:+.1f}%", border=True)
k2.metric("Bästa draget", bast["Aktie"], f"eval {bast['Eval']:+.1f}", delta_color="off", border=True)
k3, k4 = st.columns(2)
k3.metric("Fördel eller bättre", int((tabell["Eval"] >= 0.75).sum()), border=True)
k4.metric("Svaga", int((tabell["Eval"] <= -0.75).sum()), border=True)

oversikt, aktie, test = st.tabs(["Översikt", "Aktie", "Backtest"])

with oversikt:
    diagram = alt.Chart(tabell).mark_bar().encode(
        x=alt.X("Eval:Q", title="Eval"),
        y=alt.Y("Aktie:N", sort="-x", title=None),
        color=alt.condition(alt.datum.Eval > 0, alt.value("#2e9e5b"), alt.value("#d9534f")),
        tooltip=["Aktie", "Eval", "Omdöme", "Kurs", "Idag %"],
    ).properties(height=24 * len(tabell))
    st.altair_chart(diagram, use_container_width=True)
    st.dataframe(tabell, hide_index=True, use_container_width=True)

with aktie:
    val = st.selectbox("Välj aktie", tabell["Aktie"])
    d, p, (s, delar, r, vol) = detaljer[val]
    st.subheader(f"{val}: {omdome(s)} ({s:+.1f})")
    m1, m2, m3 = st.columns(3)
    m1.metric("Kurs", f"{p[-1]:.2f}", f"{(p[-1] / p[-2] - 1) * 100:+.1f}%")
    m2.metric("RSI", f"{r:.0f}")
    m3.metric("Volatilitet", f"{vol:.0%}")
    kurs = pd.Series(p, index=pd.to_datetime(d))
    st.line_chart(pd.DataFrame({"Kurs": kurs, "Snitt 50": kurs.rolling(50).mean(),
                                "Snitt 200": kurs.rolling(200).mean()}).tail(250))
    st.table(pd.DataFrame({"Poäng": [f"{v:+.1f}" for v in delar.values()]}, index=list(delar)))

with test:
    if st.button("Kör backtest"):
        try:
            res = backtest(ladda("5y", demo))
        except RuntimeError as e:
            st.error(str(e))
        else:
            if res:
                start, slut, bot, alla, index = res
                st.write(f"{start} till {slut}")
                st.metric("Börsfyren (topp 5, byte månadsvis)", f"{bot:+.0%}")
                st.metric("Alla aktier lika viktade", f"{alla:+.0%}")
                st.metric("OMXS30 (utan utdelningar)", f"{index:+.0%}")
                st.caption("Listan är dagens storbolag, vilket gör historiken för snäll.")
            else:
                st.error("För lite data för backtest.")

st.caption("Kurser från Yahoo Finance, kan vara fördröjda. Inte finansiell rådgivning.")
