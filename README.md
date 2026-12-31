# Bitcoin Vault

A Bitcoin trading simulator built with Django. Every player starts with $10,000 of play money and buys or sells at the live market price.

**No real money is involved.** There are no deposits, wallets, withdrawals or promised returns.

## Features

- Buy and sell simulated BTC at the current price
- Portfolio value, profit or loss, average buy price and trade history
- Price chart for 1 day to 1 year
- Leaderboard, and a reset button to start over

Price data comes from [CoinGecko](https://www.coingecko.com), with [Kraken](https://www.kraken.com) as an automatic backup. Trading pauses if the last price is more than 5 minutes old.

## Run it locally

```bash
git clone https://github.com/victormbah/bitcoin_investment_site
cd bitcoin_investment_site
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Run the tests with `python manage.py test`. For the admin site, run `python manage.py createsuperuser` and open `/admin/`.

## The "Buy real Bitcoin" page

It links to a licensed provider (MoonPay by default). This site never takes payments, holds Bitcoin or asks for wallet addresses. To earn commission, apply to a provider's partner programme and then set:

| Variable | Value |
|---|---|
| `BUY_BITCOIN_PARTNER_URL` | Your approved partner link, starting with `https://` |
| `BUY_BITCOIN_PROVIDER` | The provider's name, if it isn't MoonPay |

## Deploy to Render (free)

Create a free PostgreSQL database, then a free Python web service in the same region from this repository:

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt && python manage.py collectstatic --noinput` |
| Start command | `python manage.py migrate --noinput && gunicorn bitcoin_site.wsgi --workers 1 --threads 8 --bind 0.0.0.0:$PORT` |
| Health check path | `/healthz` |
| `DATABASE_URL` | The database's internal URL |
| `SECRET_KEY`, `COINGECKO_API_KEY` | As in the Railway table below |

Free services sleep after 15 minutes without visitors and take about a minute to wake. **Free databases expire after 30 days**, and Render deletes them 14 days later unless they are upgraded.

## Deploy to Railway

1. Create a project from this GitHub repository and add a **PostgreSQL** database.
2. On the web service, set these variables:

   | Variable | Value |
   |---|---|
   | `SECRET_KEY` | Output of `python -c "import secrets; print(secrets.token_urlsafe(60))"` |
   | `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` |
   | `COINGECKO_API_KEY` | Recommended: a free CoinGecko demo key, for a higher request limit |
   | `ALLOWED_HOSTS` | Only for a custom domain, e.g. `example.com` |

3. Under **Settings > Networking**, generate a domain, then redeploy.

`railway.json` handles static files, migrations and the health check. Keep it at one Gunicorn worker: the price cache is held in memory, so more workers mean more CoinGecko requests.

## Contact

Developer: Victor Mbah
Email: mbahvictor00@gmail.com
