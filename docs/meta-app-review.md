# Meta App Review Preparation Guide

Before real customers can use your Hermes Meta integration, Meta usually requires your app to pass App Review. This guide explains what you need to prepare and what to expect.

## Permissions That Typically Require Review

The exact permissions depend on how you use the Graph API. For a Messenger + Instagram DM bot, the most common reviewable items are:

- **pages_messaging** — Required to send and receive messages on behalf of a Facebook Page.
- **instagram_messaging** — Required to send and receive Instagram DMs.
- **pages_read_engagement** — Useful for reading Page metadata and engagement data.
- **pages_manage_metadata** — Sometimes needed if your integration updates Page profile or webhook settings programmatically.

When you request a permission, Meta asks:

- What feature uses it.
- Why the permission is necessary.
- How a real user experiences it.

Keep your explanations tied to the Hermes integration: for example, "pages_messaging lets the hotel concierge bot reply to guest DMs on Facebook Messenger."

## Prepare a Screencast

Meta requires a short screencast that demonstrates the user experience end to end.

Recommended flow:

1. Show a real (not test) Facebook or Instagram user sending a message to the Page.
2. Show Hermes receiving the message and generating a reply.
3. Show the reply arriving back on the user's device.
4. If applicable, show a postback or quick-reply button flow.

Tips:

- Keep the video under five minutes.
- Narrate what is happening.
- Do not edit out loading screens if they are part of a real interaction.
- Make sure the Facebook / Instagram account shown is a real account, not a test user.

## Business Verification

Many messaging permissions require Business Verification. You need:

- A verified Meta Business Account.
- A business phone number, email, and website.
- Official business documents such as a business license, tax certificate, or articles of incorporation.

To start:

1. In the app dashboard, go to **Settings > Basic**.
2. Under **Business Verification**, click **Start Verification**.
3. Follow the prompts to confirm business details and upload documents.

Verification can take from a few days to a couple of weeks depending on the region and document quality.

## Step-by-Step Review Submission

1. Finish development in Development Mode.
2. Add the permissions your app actually uses under **App Review > Permissions and Features**.
3. Request each permission. For each one:
   - Provide a clear, concise use case.
   - Upload the screencast.
   - Answer any follow-up questions from Meta reviewers.
4. Submit Business Verification if requested.
5. Wait for the review outcome. Meta may approve, reject, or ask for more details.
6. If approved, switch the app from Development Mode to Live Mode before production traffic arrives.

## What Works Before Review

While the app is in Development Mode, you can still build and test the full integration using:

- App admins.
- App developers.
- Test users created in the app dashboard.
- People added explicitly as testers under **Roles**.

This is enough to validate parsing, deduplication, message chunking, webhook signature verification, and the 24-hour window tracking.

## What Blocks Real Customer Onboarding

Real customers cannot interact with the bot until:

- Relevant permissions are approved.
- The app is switched to **Live Mode**.
- Business Verification is complete, if required.

Until then, any non-tester who messages the Page will not trigger webhooks, and any outbound API call outside the tester scope will fail.

## Timeline Expectations

| Step | Typical Duration |
|------|------------------|
| Business Verification | 3–10 business days |
| Permissions Review | 5–15 business days |
| Re-review after rejection | 3–10 business days |

Plan for at least two to four weeks from submission to production go-live.

## Checklist Before Submitting

- [ ] App is functional in Development Mode with test users.
- [ ] Only required permissions are requested.
- [ ] Screencast covers the full user journey.
- [ ] Business Verification documents are uploaded.
- [ ] `hermes-meta doctor` reports no errors.
- [ ] Webhook callback URL is stable and public (not an ngrok tunnel).
- [ ] Privacy policy URL is present in **Settings > Basic**.
- [ ] Data deletion / user contact flow is documented.

After approval, remember to switch the app to Live Mode and re-run `hermes-meta doctor` to confirm production tokens and webhook subscriptions are healthy.
