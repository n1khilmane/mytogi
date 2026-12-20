# Decisions

These are short "why X, not Y" records, each written when the decision was made. We kept them because the reasoning is more useful later than the outcome.

---

## Gemini 2.5 Flash with a thinking budget of 0, not more thinking
**Context.** We expected that letting the model "think" more would help it find several commitments in one email.
**Evidence.** On a real email containing two commitments, a thinking budget of 0 found both in about 2.7 s. Budgets of 512, 1024 and dynamic each collapsed the result to one commitment, missed the counterparty's commitment, and took 3.6 to 6.3 s. Flash-lite over-split commitments and attributed them to the wrong people.
**Decision.** We use Flash with a thinking budget of 0 and temperature 0.
**Cost.** The `google-genai` SDK forced upgrades to FastAPI, Starlette and Pydantic.
**Lesson.** Measure the knob rather than assume which way it helps.

## Single origin on the droplet, not Vercel
**Context.** The dashboard was on Vercel and the API on the droplet under a temporary hostname. A Chrome Web Store submission was about to pin the API host in the extension manifest.
**Decision.** We serve the dashboard, the API and Socket.IO from droplet nginx on one host, and cut over hard before submitting to the store.
**Why.** Adding a host permission after an extension is published disables it for every user, so the host had to be final first. One origin also removed CORS and a Vercel deploy gate based on commit author, and let frontend and backend ship from the same branch.

## Scheduled scanning stays on, even on the dev environment
**Context.** We froze a "golden" snapshot and made the live droplet the `dev` environment. Then we found that the founders were using dev as their real daily instance.
**Decision.** Celery beat stays on, because scheduled inbox scanning *is* the product. Tests are scoped to test accounts and a run marker, so they can overlap with real scans safely.

## Privacy policy as an in-app page, with retention stated honestly
**Context.** The Chrome Web Store needs a privacy policy URL. When we fact-checked the draft against the data model, we found prompts, which include email bodies, were stored with no time limit.
**Decision.** A plain `/privacy` route in the app that states the real retention: data is kept while the account is active and deleted within 30 days of a request. Every time the policy text changes, it is re-audited against the schema.
**Lesson.** A privacy policy is a spec, and the code has to match it.

## "Owner is not the user" hides the waiting-on card, even for your own asks
**Context.** A pilot user flagged a "waiting on" card about a colleague's project, created from text quoted in his own reply. The ownership gate reached the right verdict, but it only *labelled* outbound cards. The dependency gate missed it because the model left out the key: the key wasn't in the prompt's JSON example.
**Decision.** If the user doesn't own the project, the card is hidden. The gate key goes in the JSON example as a boolean with no `reason` field, because a reason field primed the model and flipped ambiguous cases. The ownership trust floor was raised from 0.75 to 0.8.
**Trade-off we accepted.** A legitimate ask about a colleague's project is hidden too. It can be recovered through an endpoint.
**Lesson.** LLMs emit the fields your example shows, not the fields your prose asks for.

## Architecture classifier ships dark until it scores 80% on its eval
**Context.** A new classifier sorted commitments into a taxonomy of domains and modes. It was the only new Gemini spend in a 7-PR stack.
**Decision.** Shadow mode and the API defaulted on, and the classifier itself was flag-gated off. Prompt v1 failed the gate. v2 added explicit rules for the cases v1 missed, such as buyer direction, channel-partner cues, and the difference between "relaying" a decision and making it. v2 scored 11/11 on the verified set, and domain 95% / mode 84% on unverified candidates.
**Caveat we wrote down at the time.** 11 cases is thin, and the prompt was tuned on them. Passing the gate is necessary, not sufficient.
