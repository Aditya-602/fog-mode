# Fog Mode

**Two trains, one tight change, and fog on the line. Fog Mode tells you early when your connection is in trouble, and what to catch instead.**

Built for the WeMakeDevs x AWS Winter Hacks hackathon.

![The Fog Mode landing page: a train's headlights in the fog beside the Kanpur Central station board](docs/hero.jpg)

![A missed connection: train 1 has arrived 25 minutes late and train 2 is leaving into the fog](docs/missed.jpg)

## The problem

Every winter, dense fog across north India makes trains run late. If your trip has one train, you wait. If it has two, a 20-minute delay on the first can cost you the second, and you often find out on the platform.

Knowing the delay isn't enough. You need to know whether you will still make the change, and the data that answers that is patchy: updates arrive late, go missing or contradict each other. An app that alerts on every wobble gets muted. One that waits for certainty is too late.

Fog Mode takes both legs of a trip and shows:

- a state: **SAFE**, **AT RISK** or **MISSED**, with a confidence level
- one plain sentence explaining why
- the slack in minutes: best, typical and worst case
- the next two services you could realistically catch

It emails you when the state changes, and only then.

## How it decides

All of the logic is in one pure module, [`src/risk.py`](src/risk.py). It has no AWS imports and never reads the clock, so any decision can be replayed in a test.

```mermaid
flowchart LR
    U[Train update] --> M[Keep the newest<br/>plausible report]
    M --> E["Estimated arrival =<br/>timetable + delay"]
    E --> W{Update older<br/>than 10 min?}
    W -- yes --> X[Widen the worst case]
    W -- no --> S
    X --> S["Slack = train 2 departure<br/>- (arrival + transfer time)"]
    S --> R[SAFE / AT RISK / MISSED]
    R --> H[Hysteresis]
    H --> A{Different from the<br/>last alert sent?}
    A -- worse --> N[Alert now]
    A -- better --> C[Alert once the<br/>cooldown is over]
    A -- same --> Q[Stay quiet]
```

### Slack and state

Transfer time is a range, so slack is too: `slack_best`, `slack_typical` and `slack_worst` use the minimum, typical and maximum transfer times.

| State | Rule |
|---|---|
| SAFE | `slack_worst >= 5` |
| MISSED | `slack_typical < 0` **and** the data is fresh |
| AT RISK | everything else: the margin is thin, or it looks missed but the data is too old to be sure |

### Patchy data

| Problem | What happens |
|---|---|
| Stale update (over 10 min old) | The worst case grows by 0.5 min per extra minute, up to 30. The best case never improves, because fog delays tend to grow. |
| No update at all | Assume on time with at least 10 min of uncertainty, growing once the train should have left. Confidence is LOW, and the state is never MISSED. |
| Old report arrives late | Ignored; the newest timestamp wins. |
| Two reports, same timestamp | The larger delay wins, unless one confirms arrival. |
| "On time", but still running after it was due | The contradiction is added to the uncertainty. |
| Confirmed arrival | Never goes stale. |

### Alerts people won't mute

- **Getting worse is immediate.** A MISSED alert is never held back by an earlier AT RISK one.
- **Getting better has to be earned.** It needs fresh data and 3 minutes of extra margin (hysteresis), then waits for the 15-minute cooldown. If the delay bounces back first, you never hear about it.
- **The same alert can't repeat within a cooldown.** Two identical alerts always have an improvement between them, and that improvement had to wait. A test checks this over 300 random trips.
- **After train 2 leaves**, only a confirmed miss is still worth a message.

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| F[Lambda: API<br/>Function URL]
    F --> D[(DynamoDB<br/>trips, TTL)]
    EV[EventBridge<br/>every minute] --> K[Lambda: checker]
    K <-->|conditional writes| D
    K --> P[Train data provider]
    K --> T[SNS topic] --> I[Email]
```

| Service | Job |
|---|---|
| **EventBridge** | Triggers the checker every minute. |
| **Lambda** | `api.py` creates and reads trips and serves the page. `checker.py` re-evaluates active trips and sends alerts. |
| **DynamoDB** | One item per trip: legs, last delay, state, last alert and history. TTL deletes it a day after the trip. |
| **SNS** | Emails the alerts. |

**No double alerts.** EventBridge can deliver twice and runs can overlap. Each run claims an alert in the same conditional write that saves the new state, and only the run whose write succeeds may publish. If it crashes before confirming, the claim expires after 45 seconds and the next run takes over, so the alert isn't lost either.

**One origin.** The API Lambda serves the frontend files from a layer, so there is no public bucket and the page and API share one HTTPS address.

**Least privilege.** The API can only get and put items in this table. The checker can only scan and update the table and publish to this topic.

## The frontend

The page is one live 3D scene of a foggy platform, built in Three.js with no downloaded models. After you create a trip, the scene shows its real state:

| In the scene | What drives it |
|---|---|
| Train 1's distance | Minutes until its estimated arrival |
| Train 2 pulling away | Its departure time |
| Fog density | Confidence in the forecast |
| Signal lamp | SAFE, AT RISK or MISSED |
| Yellow station board | The station you picked |

There is no build step. Three.js and the font are bundled in `frontend/vendor/`, so nothing loads from a CDN. Rendering quality drops automatically on slower devices, reduced-motion settings are respected, and the page still works without WebGL.

## Assumptions and limitations

- **Train data is simulated.** There is no live feed. `RealProvider` in [`src/providers.py`](src/providers.py) is a documented stub for one. Scenarios are deterministic, and a `speed` setting fast-forwards them. Alternative services are simulated too, and labelled that way.
- **Transfer times are estimates**, not measurements. Samples (min / typical / max minutes) from [`src/stations.py`](src/stations.py):

  | Station | Same platform | Footbridge |
  |---|---|---|
  | New Delhi | 2 / 5 / 10 | 7 / 14 / 25 |
  | Kanpur Central | 2 / 4 / 8 | 5 / 10 / 18 |
  | Agra Cantt | 2 / 3 / 6 | 4 / 8 / 14 |
  | Any other station | 2 / 5 / 10 | 5 / 12 / 22 |

- **The thresholds are judgement calls** (5 min buffer, 10 min stale, 0.5 min/min growth, 3 min hysteresis, 15 min cooldown). They haven't been tuned on real delay data.
- **Train 2 is assumed to leave on time.** This is the cautious choice, but in fog it may be late as well.
- **One shared inbox.** Every alert goes to the stack's single topic, so this is a demo, not a multi-user service. Anyone with the URL can create a trip, and therefore trigger an email to its owner.
- **Delivery is at least once.** If SNS accepts a message and the checker then dies before confirming, one duplicate is possible.
- **The checker scans the table each minute.** That suits a demo; thousands of trips would need an index and a queue.

`frontend/vendor/` contains [Three.js](https://threejs.org) (MIT) and [Archivo](https://github.com/Omnibus-Type/Archivo) (SIL OFL); their licences are alongside.

## Run it locally

Needs Python 3.12. No AWS account or Docker: AWS is mocked in memory.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python scripts/local.py check      # walk through four scenarios
.venv/bin/python scripts/local.py serve 5    # app on http://localhost:8000
```

## Deploy

Needs the AWS CLI with credentials, and the SAM CLI.

```bash
sam validate --lint
sam build
sam deploy --stack-name fog-mode --region ap-south-1 \
  --capabilities CAPABILITY_IAM --resolve-s3 \
  --parameter-overrides AlertEmail=you@example.com
```

Then open the confirmation link SNS emails you; nothing is delivered until you do. The `AppUrl` output is the app. Try it with curl:

```bash
URL=$(aws cloudformation describe-stacks --stack-name fog-mode --region ap-south-1 \
  --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text)
python3 scripts/demo_trip.py fog_buildup 10 |
  curl -s "${URL}trips" -H 'content-type: application/json' -d @-
```

Remove everything with `sam delete --stack-name fog-mode --region ap-south-1`.

## Layout

```
template.yaml         all AWS resources
src/risk.py           the decision logic (pure)
src/providers.py      train data: simulator and real-feed stub
src/stations.py       transfer-time assumptions
src/trips.py          validation, evaluation, alert text
src/store.py          DynamoDB access
src/api.py            API Lambda
src/checker.py        scheduled Lambda
frontend/             page, styles, app logic and scene.js (the 3D station)
scripts/              local runner, demo payload, browser test
tests/                unit and integration tests
```
