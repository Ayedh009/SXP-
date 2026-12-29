"""فحص يدوي: هل ياهو يعطي سلسلة SPX كاملة (عقود مفتوحة + IV) تكفي لرسم الجاما لكل سترايك؟ ما يرسل ولا يحفظ."""
import yfinance

t = yfinance.Ticker("^SPX")
spot = t.history(period="1d", interval="1m")["Close"].iloc[-1]
exps = list(t.options)[:3]
print("spot", round(float(spot), 2), "| expiries", exps)
for exp in exps:
    c = t.option_chain(exp)
    for name, f in (("calls", c.calls), ("puts", c.puts)):
        near = f[(f.strike - spot).abs() <= 60]
        print(exp, name, "rows", len(f), "| near", len(near), "| OI>0", int((near.openInterest > 0).sum()),
              "| IV ok", int(near.impliedVolatility.between(0.03, 2).sum()), "| OI sum", int(near.openInterest.fillna(0).sum()))
    print(c.calls[(c.calls.strike - spot).abs() <= 25][["strike", "openInterest", "volume", "impliedVolatility"]].to_string(index=False))

c = t.option_chain(exps[0])
for name, f in (("PUTS", c.puts), ("CALLS", c.calls)):
    print(name)
    print(f[f.strike.isin([7350, 7400, 7410, 7415, 7420, 7425])][["contractSymbol", "strike", "openInterest", "volume", "impliedVolatility", "lastTradeDate"]].to_string(index=False))
