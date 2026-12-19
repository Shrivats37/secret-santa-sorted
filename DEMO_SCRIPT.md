# Demo video script (target 2:40, hard limit 3:00)

**Setup before recording**
- Deploy first and use the live AppUrl, not localhost.
- Phone-sized browser window (Chrome DevTools → device toolbar → iPhone 12/13/14), zoom 100%.
- Have 4 browser profiles or windows ready: you (organizer) plus 3 friends in Incognito or other profiles. Pre-fill names so you're not typing on camera: Pihu, Aman, Riya, Kabir.
- Turn off notifications. Record with OBS or the Windows Game Bar (Win+G) at 1080p.
- Speak slowly. Cut dead time while editing.

---

**0:00–0:20 · The problem** (show the home screen)
> "Every December our hostel wing does Secret Santa, and it's always chaos. Someone draws their own name, roommates get each other, and the WhatsApp group fills with 'what does Kabir even want?' So I built Secret Santa, Sorted."

**0:20–0:45 · Create and invite** (organizer window)
- Type the group name, your name, ₹500, and 25 Dec. Tap **Create group**.
- Point at the private link card: "No sign-up, no passwords. This private link is my key."
- Tap **Share on WhatsApp** to show the pre-written message, then close it.
> "I share one link in the group chat and that's it."

**0:45–1:10 · Friends join and add wishlists** (switch to a friend window)
- Open the invite, type "Aman", join.
- Add a wishlist: "Cricket ball, Hoodie" plus the note "Size L". Save.
> "Only Aman's Secret Santa will ever see this list."
- Quick cut: the other friends have joined too.

**1:10–1:35 · Fair draw** (organizer window)
- Show "Who's in" with the wishlist ticks.
- Add the rule **Aman ✕ Riya**: "They're roommates, so they shouldn't get each other."
- Tap **Draw names**.
> "No one gets themselves, the rules are respected, and it makes one big gift circle, so nobody just swaps gifts."

**1:35–2:05 · Reveal, AI ideas, anonymous chat**
- Tap **Tap to reveal** to show the giftee and their wishlist.
- Type the hint "always cold, loves chai" and tap **Suggest gifts**.
> "If I'm stuck, Amazon Bedrock suggests gifts that fit the wishlist and my ₹500 budget."
- In the chat, send "Tea or coffee person? ☕".
- Switch to the giftee window, open **My Secret Santa**, show the message from "Your Secret Santa", and reply.
> "They can answer without ever knowing it's me."

**2:05–2:20 · Organizer progress**
- Tick **I've got my gift ready** in two windows. Show the progress bar in the organizer view.

**2:20–2:45 · Where AWS fits** (show the architecture diagram from the README, or the AWS console)
> "It's fully serverless and deployed with one AWS SAM command. API Gateway is the front door, one Python Lambda runs the app, and DynamoDB stores everything. The draw is a single DynamoDB transaction, so it can never half-happen, and a TTL deletes every group after 90 days. Amazon Bedrock with Nova Lite writes the gift ideas."

**2:45–2:55 · Close**
> "Secret Santa, Sorted. One link, no chaos. Try it at [your link]."

---

**Quick checklist for judges' criteria**
- Who it's for and why now: hostels, classes and offices running Secret Santa this December ✅
- Built on AWS: SAM, API Gateway, Lambda, DynamoDB, Bedrock ✅
- Easy to use: no sign-up, WhatsApp sharing, mobile-first ✅
- Works: show one smooth run, with no errors on screen ✅
- Under 3 minutes ✅
