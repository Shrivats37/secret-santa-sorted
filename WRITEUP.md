# Secret Santa, Sorted: running a hostel gift exchange without the chaos

*Winter Hacks 2026 · WeMakeDevs × AWS Builder Center*

## The problem

Every winter, someone in our hostel wing decides we should do Secret Santa. Then the usual mess starts. We write names on paper chits, and someone draws their own name, so we start over. Two roommates draw each other. Half the group doesn't know what to buy, so the WhatsApp group fills with "guys what does Kabir like??", which ruins the surprise. And the organizer has no idea who has actually bought a gift until the day of the exchange.

It's a small problem, but almost every hostel, class and office in India runs into it in December. I wanted to build something a group could use in one evening, without anyone having to download an app or make an account.

## What I built

**Secret Santa, Sorted** is a mobile-first web app that runs a gift exchange from start to finish.

1. The organizer creates a group with a name, a budget in rupees and the exchange day, then shares the invite link on WhatsApp.
2. Friends open the link, type their name, and add a private wishlist and a short note ("size M, love chai, no perfumes").
3. The organizer can add "can't draw each other" rules for roommates or couples, then taps **Draw names**.
4. Everyone taps to reveal who they're buying for and sees that person's wishlist.
5. If they're stuck, they can ask their giftee a question in an **anonymous chat**, or ask for **AI gift ideas** that fit the budget.
6. People tick "I've got my gift ready", and the organizer sees a progress bar.

There are no passwords. Each person gets a private link that works as their key, so they can open the group on their phone or laptop.

## How it works on AWS

The whole app is serverless and defined in one **AWS SAM** template, so it deploys with a single `sam deploy`.

- **Amazon API Gateway (HTTP API)** is the public HTTPS front door, with throttling turned on.
- **AWS Lambda** (Python 3.12 on arm64) is one small function. It serves the web page and handles the JSON API.
- **Amazon DynamoDB** stores everything in a single table: groups, members, wishlists and messages. Two features mattered here:
  - **Transactions:** the draw writes every person's match and locks the group in one all-or-nothing transaction. If someone joins at the same moment, the draw fails cleanly and asks you to retry. It never leaves half the group without a match.
  - **TTL:** every item expires 90 days after the group is created, so people's wishlists and messages don't sit around forever.
- **Amazon Bedrock** with **Amazon Nova Lite** writes the gift ideas. I send the giftee's wishlist, their note, the budget and an optional hint from the Santa, and ask for five ideas that are easy to buy in India, returned as JSON. I call it through the APAC cross-region inference profile from the Mumbai region and cap it at five requests per person.

## The draw

This was the most interesting part to get right. A random shuffle isn't enough:

- nobody should draw themselves,
- "can't draw each other" pairs must be respected in both directions,
- and ideally it should be **one big circle** (A → B → C → … → A), so two people don't simply swap gifts.

I wrote a small randomized backtracking search that tries to build a single circle first. If the rules make that impossible, it falls back to any valid assignment. If even that's impossible, it tells the organizer to remove a rule. The tests run hundreds of random draws for each case, plus an 80-person group with 39 rules, and check every result.

## Keeping secrets secret

The whole point of Secret Santa is that you don't know who your Santa is, so I was careful about what reaches the browser:

- The server knows who everyone's Santa is, because it needs that to deliver anonymous messages. That information is never sent to the browser.
- Private-link tokens are random, and only a SHA-256 hash is stored.
- Your match stays blurred until you tap reveal, and nothing on the page hints at it before then.

## Running it in a locked-down AWS sandbox

My personal AWS account was stuck in identity verification, so I deployed the live demo into a free AWS Builder Center sandbox. That sandbox blocks CloudFormation, DynamoDB and IAM role creation. Instead of giving up on a live link, I added a small S3 storage adapter that speaks the same table calls the app already uses, and deployed the Lambda function and HTTP API directly with the AWS CLI. The SAM + DynamoDB version is still the main design; the same test suite runs against both.

## What I learned

- A single DynamoDB table with clear key patterns (`GROUP#id` plus `META`, `MEMBER#id` and `MSG#...`) was enough for the whole app, and a single Lambda kept things simple to deploy and debug.
- DynamoDB transactions are the right tool for any "all or nothing" moment, like the draw.
- Bedrock's Converse API made it easy to switch models with a template parameter, without touching the code.
- One feature that really works beats five half-done ones. I left out email reminders so I could polish the core flow.

## What's next

- Reminders a day before the exchange using EventBridge Scheduler and SNS
- A reveal-party mode on gift day
- Product previews for wishlist links

**Try it:** https://0wd7aeu7qe.execute-api.us-west-2.amazonaws.com/ (temporary AWS sandbox)
**Code:** https://github.com/Shrivats37/secret-santa-sorted
**Demo video:** [video link]
