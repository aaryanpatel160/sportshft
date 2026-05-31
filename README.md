# sportshft

Low-latency betting exchange pipeline experiments.

## Betfair stream connection

The Betfair adapter is implemented with only Python standard-library modules:

- certificate login against Betfair SSO
- raw SSL socket connection to the Exchange Stream API
- stream authentication using the returned session token
- one-market stream ingestion into the shared normalized model

The code is structured so other exchanges can emit the same core models:

```text
src/sportshft/
  core/
    models.py
  exchanges/
    betfair/
      client.py
      stream.py
      market_state.py
```

Create `.env` from `.env.example`, then run:

```powershell
python scripts/test_betfair_stream.py
```

Run a short one-market ingestion smoke test:

```powershell
python -B scripts/ingest_one_betfair_market.py --seconds 20
```

By default the script discovers the next horse racing WIN market. To force a
specific market:

```powershell
python -B scripts/ingest_one_betfair_market.py --market-id 1.234567890 --seconds 20
```

The certificate file must be uploaded to the Betfair account before
non-interactive login will work:

```text
certs/client-2048.crt
```

Keep the private key local:

```text
certs/client-2048.key
```

## Matchbook polling connection

The Matchbook adapter is also standard-library only:

- JSON login against `bpapi/rest/security/session`
- `session-token` authentication on subsequent requests
- polling reads from `edge/rest/events` and `edge/rest/events/{event_id}/markets/{market_id}`
- conversion into the same `MarketSnapshot` model used by Betfair

Add these values to `.env`:

```text
MATCHBOOK_USERNAME=
MATCHBOOK_PASSWORD=
MATCHBOOK_CURRENCY=GBP
```

Smoke-test login/session validation:

```powershell
python scripts/test_matchbook_api.py
```

Run a short one-market polling ingest:

```powershell
python -B scripts/ingest_one_matchbook_market.py --seconds 20 --interval 1
```

Check local monthly GET usage without calling Matchbook:

```powershell
python scripts/show_matchbook_usage.py
```

To force a specific market:

```powershell
python -B scripts/ingest_one_matchbook_market.py --event-id 33202418229600081 --market-id 33202476880800081 --seconds 20
```

Matchbook GET requests are counted locally before each request and stored in
`.usage/matchbook_usage.json`. The default hard cap is `1,000,000` GET requests
per Europe/London calendar month, configurable with `MATCHBOOK_MONTHLY_GET_LIMIT`
and `MATCHBOOK_USAGE_TIMEZONE`.
