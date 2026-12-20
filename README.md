# Fog Mode

**Two trains, one tight change, and fog on the line. Know early if you'll miss your connection, and what to catch instead.**

![A train's headlights in the fog beside the Kanpur Central station board](docs/hero.jpg)

Winter fog delays trains across north India, and live updates are patchy. Fog Mode turns them into one clear answer, and emails you only when that answer changes.

## See it work

| Safe | At risk | Missed |
|:---:|:---:|:---:|
| ![Green signal, train 2 waiting](docs/safe.jpg) | ![Amber signal, train 1 running late](docs/at-risk.jpg) | ![Red signal, train 2 leaving into the fog](docs/missed.jpg) |

The 3D station shows your real trip: train 1 approaches as its arrival nears, fog thickens as confidence drops, and train 2 leaves on time.

| Your slack, minute by minute | Pick your station |
|:---:|:---:|
| ![Chart of slack falling below zero, with the next trains](docs/slack-chart.jpg) | ![Trip form beside the station board](docs/form.jpg) |

<p align="center">
  <img src="docs/mobile-hero.jpg" width="30%" alt="Landing page on a phone">
  <img src="docs/mobile-at-risk.jpg" width="30%" alt="At risk on a phone">
  <img src="docs/mobile-chart.jpg" width="30%" alt="Slack chart on a phone">
</p>

## How it decides

```mermaid
flowchart LR
    U[Train update] --> E[Estimated arrival] --> S["Slack: best,<br/>typical, worst"]
    S --> A["SAFE<br/>worst case has 5+ min"]
    S --> B["AT RISK<br/>thin margin or old data"]
    S --> C["MISSED<br/>typical change fails,<br/>on fresh data"]
```

- **Old data widens the worst case**, and can never declare a miss.
- **Bad news goes out at once.** Good news has to hold first.
- **No repeats, no flapping.** One alert per change.

It's all in one pure, tested module: [`src/risk.py`](src/risk.py).

## Built on AWS

```mermaid
flowchart LR
    B[Browser] --> F[Lambda: API + site] --> D[(DynamoDB)]
    EV[EventBridge<br/>every minute] --> K[Lambda: checker] <--> D
    K --> T[SNS] --> I[Email]
```

Conditional writes in DynamoDB stop overlapping checks from alerting twice.

## Run it

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q                # tests
.venv/bin/python scripts/local.py serve 5    # http://localhost:8000, AWS mocked
```

## Deploy

```bash
sam build
sam deploy --stack-name fog-mode --region ap-south-1 --capabilities CAPABILITY_IAM \
  --resolve-s3 --parameter-overrides AlertEmail=you@example.com
```

Open the confirmation link SNS emails you, then visit the `AppUrl` output.

## Good to know

- **Train data is simulated**, including the alternative services. A real feed plugs in through [`src/providers.py`](src/providers.py).
- **Transfer times are estimates**, e.g. 5 / 10 / 18 min (fastest / typical / slowest) by footbridge at Kanpur Central. See [`src/stations.py`](src/stations.py).
- **Alert thresholds are judgement calls**, not yet tuned on real delays.
- **Train 2 is assumed to leave on time.**
- **All alerts go to one inbox**, so this is a demo rather than a multi-user service.

Made for the WeMakeDevs x AWS Winter Hacks hackathon. Uses [Three.js](https://threejs.org) (MIT) and [Archivo](https://github.com/Omnibus-Type/Archivo) (OFL).
