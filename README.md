# 🎁 Secret Santa, Sorted

**Gift exchanges for your hostel wing, class or office, minus the chaos.**

Every December someone in the group ends up running Secret Santa from a WhatsApp chat: names on paper chits, a few people who draw themselves, roommates who draw each other, and endless "what does Riya even want?" messages. Secret Santa, Sorted fixes that in one link.

Built for **Winter Hacks 2026 (WeMakeDevs × AWS Builder Center)**.

**Live demo:** https://0wd7aeu7qe.execute-api.us-west-2.amazonaws.com/ (runs in a temporary AWS Builder Center sandbox, so it may be offline after Dec 20, 2026. See *Deploying to a locked-down sandbox* below.)

<p align="center">
  <img src="docs/home.png" width="190" alt="Home screen">
  <img src="docs/organizer.png" width="190" alt="Organizer tools">
  <img src="docs/reveal.png" width="190" alt="Reveal your giftee">
  <img src="docs/chat.png" width="190" alt="Anonymous chat">
</p>

## What it does

- **Create a group in under a minute.** Set a name, a budget in ₹ and the exchange day, then share the invite on WhatsApp.
- **No sign-up, no passwords.** Each person gets a private link that works as their key on any device.
- **Private wishlists.** Only your Secret Santa ever sees your list and your note (sizes, likes, "no perfumes please").
- **A fair draw.** Nobody gets themselves, and the organizer can add "can't draw each other" rules for roommates, couples or siblings. The draw makes one big gift circle where possible, so no two people just swap gifts.
- **Tap to reveal.** Your match stays hidden until you tap.
- **Anonymous chat.** Ask your giftee "tea or coffee?" without giving yourself away. They can reply.
- **AI gift ideas.** Stuck? Amazon Bedrock suggests five gifts that fit their wishlist and your budget, and are easy to buy in India.
- **Organizer dashboard.** See who has added a wishlist and who has their gift ready.
- **Privacy by default.** Every group is deleted automatically after 90 days (DynamoDB TTL).

## How AWS fits

```
Phone browser ──HTTPS──▶ Amazon API Gateway (HTTP API, rate-limited)
                                │
                                ▼
                         AWS Lambda (Python 3.12, arm64)
                         • serves the web app at /
                         • JSON API under /api
                         • fair-draw algorithm
                          │                     │
                          ▼                     ▼
                 Amazon DynamoDB         Amazon Bedrock
                 (single table, TTL,     (Amazon Nova Lite,
                  transactions)           gift ideas)
```

| Service | What it does here |
|---|---|
| **AWS SAM** (open source) | Defines the whole stack in `template.yaml` and deploys it with one command |
| **Amazon API Gateway** (HTTP API) | Public HTTPS endpoint, with throttling so nobody can hammer it |
| **AWS Lambda** | One small Python function: serves the page and runs the API |
| **Amazon DynamoDB** | Stores groups, members, wishlists and messages in one table. The draw is a single **transaction**, so it can never half-happen. **TTL** deletes old groups. |
| **Amazon Bedrock** | Amazon Nova Lite writes gift ideas, through the APAC cross-region inference profile |

It's fully serverless, so it costs close to ₹0 when nobody is using it and scales up on gift day.

### Security notes

- Private links carry a random 32-character token. Only a SHA-256 hash is stored, and checks use constant-time comparison.
- Nobody's Santa is ever sent to their browser. The server keeps `santaId` to itself and only uses it to route anonymous messages.
- All user text is escaped before it's shown on the page, and input lengths are limited on the server.
- AI requests are capped at 5 per person to control cost.

## Project layout

```
template.yaml        AWS SAM template (API Gateway + Lambda + DynamoDB + Bedrock access)
src/app.py           Lambda handler: routes, data access, Bedrock call
src/draw.py          Fair draw algorithm (single gift circle, exclusions, fallback)
src/store_s3.py      S3 storage fallback for sandboxes without DynamoDB
deploy-sandbox.sh    CLI deploy for locked-down sandboxes (no CloudFormation)
src/static/index.html  The whole frontend (vanilla JS, mobile-first)
dev_server.py        Run everything locally with a fake DynamoDB (no AWS needed)
tests/               pytest tests for the draw and the full API flow
```

## Deploy to AWS (about 10 minutes)

The easiest way is **AWS CloudShell**. It runs in your browser and already has the AWS CLI and SAM CLI installed.

1. Sign in to the AWS Console and switch the region (top right) to **Asia Pacific (Mumbai) ap-south-1**.
2. Open **CloudShell** (the `>_` icon in the top bar).
3. Upload the project zip (**Actions → Upload file**), then run:
   ```bash
   unzip secret-santa-sorted.zip && cd secret-santa-sorted
   sam deploy --guided
   ```
4. Answer the prompts:
   - Stack name: `secret-santa-sorted`
   - Region: `ap-south-1`
   - Parameter GiftIdeasModelId: press Enter to keep `apac.amazon.nova-lite-v1:0`
   - Confirm changes before deploy: `N`
   - Allow SAM CLI IAM role creation: `Y`
   - "SantaFunction may not have authorization defined, Is this okay?": `y` (the app checks its own private links)
   - Save arguments to config file: `Y`
5. When it finishes, copy the **AppUrl** from the Outputs. That's your live, shareable link.

To update after a code change, just run `sam deploy` again. To delete everything, run `sam delete`.

> **If gift ideas say "taking a break":** open the Bedrock console in ap-south-1 and check that Amazon Nova models are available to your account. You can also redeploy with another model, for example
> `sam deploy --parameter-overrides GiftIdeasModelId=global.amazon.nova-2-lite-v1:0`.
> The rest of the app works even if Bedrock is unavailable.

**Deploying from your own laptop instead:** install the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html), run `aws configure`, then follow step 3 onward.

## Deploying to a locked-down sandbox

The live demo runs in an AWS Builder Center workshop sandbox. That account blocks CloudFormation, DynamoDB and creating IAM roles, so `sam deploy` can't run there. For that case the app has a small S3 storage fallback (`src/store_s3.py`, switched on with `STORAGE=s3`) that supports exactly the table calls the app makes, and `deploy-sandbox.sh` creates the Lambda function and HTTP API with the AWS CLI instead. Everything else (API Gateway, Lambda, Bedrock gift ideas) is the same. The tests run the whole API suite against both storage options.

## Run it locally (no AWS account needed)

```bash
pip install boto3 "moto[dynamodb]"
python dev_server.py
# open http://localhost:8000
```

DynamoDB is faked in memory and gift ideas return sample answers. Open the invite link in a second browser (or a private window) to play as another person.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover the draw rules (300 random draws per case, exclusions, impossible rules, an 80-person group) and the full API flow: create, join, wishlists, organizer-only actions, the draw, privacy checks, anonymous chat, gift status and AI ideas.

## What's next

- Email or WhatsApp reminders a day before the exchange (EventBridge Scheduler + SNS)
- Wishlist links with product previews
- A "reveal party" mode where everyone finds out who their Santa was on gift day
