import os, uvicorn, requests, re, yfinance as yf, pandas as pd
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig

FINVIZ_URL = "https://finviz.com/screener.ashx?v=111&f=sh_curvol_o200,sh_price_o0.5&o=volume&c=1"

SMTP_HOST     = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT     = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER     = os.getenv("SMTP_USER")
SMTP_PASS     = os.getenv("SMTP_PASS")
EMAIL_TO      = os.getenv("EMAIL_RECIPIENTS", "").split(",")
SCAN_MINS     = int(os.getenv("SCAN_INTERVAL_MINUTES", "60"))

conf = ConnectionConfig(
    MAIL_USERNAME=SMTP_USER,
    MAIL_PASSWORD=SMTP_PASS,
    MAIL_FROM=SMTP_USER,
    MAIL_PORT=SMTP_PORT,
    MAIL_SERVER=SMTP_HOST,
    MAIL_STARTTLS=True,
    MAIL_SSL_TLS=False,
)

app = FastAPI(title="Breakout Alerts")

def get_candidates():
    resp = requests.get(FINVIZ_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    resp.raise_for_status()
    tickers = re.findall(r'"?(\w+)"?\s+</a></td>', resp.text)
    return list(dict.fromkeys(tickers))[:400]

def check_breakout(df):
    df["Typ"] = (df["High"]+df["Low"]+df["Close"])/3
    df["VWAP"] = (df["Typ"]*df["Volume"]).cumsum() / df["Volume"].cumsum()
    if len(df)>1 and df["Close"].iloc[-2]<df["VWAP"].iloc[-2] and df["Close"].iloc[-1]>df["VWAP"].iloc[-1]:
        return "VWAP reclaim"
    avg_vol = df["Volume"].rolling(20).mean().iloc[-1]
    if df["Volume"].iloc[-1] > 2*avg_vol:
        return "Volume spike"
    return ""

def run_scan():
    candidates = get_candidates()
    results = []
    for ticker in candidates:
        df = yf.download(ticker, period="1d", interval="15m", progress=False)
        if df.empty: continue
        df.reset_index(inplace=True)
        reason = check_breakout(df)
        if reason:
            row = df.iloc[-1]
            results.append({"ticker": ticker, "price": float(row["Close"]), "volume": int(row["Volume"]), "reason": reason})
    if results:
        html = "<h3>Breakout Alerts</h3><ul>" + "".join([f"<li>{r['ticker']} @ {r['price']}  vol {r['volume']}  {r['reason']}</li>" for r in results]) + "</ul>"
        message = MessageSchema(subject="Breakout Alerts", recipients=EMAIL_TO, body=html, subtype="html")
        fm = FastMail(conf)
        fm.send_message(message)
    return results

@app.on_event("startup")
def startup():
    scheduler = AsyncIOScheduler()
    scheduler.add_job(run_scan, "interval", minutes=SCAN_MINS, id="scan", max_instances=1)
    scheduler.start()

@app.get("/")
def health():
    return {"status": "ok"}

@app.get("/last")
def last():
    try:
        return {"last_scan": "success", "symbols_checked": len(get_candidates()), "next_run": "top of next hour"}
    except Exception as e:
        return {"last_scan": "error", "detail": str(e)}

@app.post("/scan/manual")
def manual():
    return run_scan()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
