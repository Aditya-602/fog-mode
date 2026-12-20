# Demo video script (about 2:45)

## Before recording

1. Deploy (see the README) and confirm the SNS email subscription.
2. In a terminal at the repo root:

   ```bash
   export REGION=ap-south-1
   out() { aws cloudformation describe-stacks --stack-name fog-mode --region $REGION \
     --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
   export URL=$(out AppUrl) CHECKER=$(out CheckerFunctionName) LOGS=$(out CheckerLogGroup)
   echo "$URL"
   ```

3. Open the app in one tab and your inbox in another.

At 10x speed the checker runs every minute, so fog_buildup usually takes 3 to 4 minutes to reach MISSED. Record in one take and cut the waits, or say "a few minutes later".

## Script

**0:00 - 0:20 | The landing page. Scroll slowly through the story to the form.**

> "Every winter, fog makes trains across north India run late. If your trip has two trains, one delay can cost you the second, and you usually find out on the platform. Fog Mode warns you before that."

**0:20 - 0:45 | Leave the defaults: "Fog thickens", 10 times faster. Press "Watch this connection".**

> "I enter both trains and where I change. Train data is simulated here, so I can replay a foggy morning ten times faster. Right now it's safe: even the worst case leaves ten minutes."

**0:45 - 1:15 | The signal turns amber and the fog thickens. Show the AT RISK email.**

> "The fog builds and the state moves to at risk. It tells me why in one sentence: the typical change still works, the worst case doesn't. And here's the email. One email, not one per update."

**1:15 - 1:40 | The signal turns red. Scroll down to the chart, then the next trains.**

> "Now it's likely missed. The band is best to worst case, and you can watch it sink through zero. I already have the next two trains I can actually reach."

**1:40 - 2:10 | Show `classify` and `decide_alert` in src/risk.py, then run:**

```bash
.venv/bin/python -m pytest -q
```

> "The hard part is deciding when to alert on patchy data. Transfer time is a range. Old data widens the worst case, but can never declare a miss. Bad news goes out at once; good news has to hold. It's one pure, tested module."

**2:10 - 2:35 | Show the README architecture diagram, then run:**

```bash
aws logs tail $LOGS --region $REGION --since 10m --format short | grep alert_published
```

> "It all runs on AWS. EventBridge triggers a Lambda every minute, DynamoDB holds each trip, and SNS sends the email. A conditional write means two overlapping runs can't both alert. The logs show each alert published once."

**2:35 - 2:45 | Back to the app**

> "Fog Mode: know before you're standing on the platform."

## Backup commands

Create the trip from the terminal:

```bash
python3 scripts/demo_trip.py fog_buildup 10 |
  curl -s "${URL}trips" -H 'content-type: application/json' -d @-
```

Run the checker now instead of waiting for the next minute (safe: it cannot double-alert):

```bash
aws lambda invoke --function-name $CHECKER --region $REGION /dev/stdout
```

For a happier ending, use `sudden_recovery`: at risk, then one "back on track" email.
