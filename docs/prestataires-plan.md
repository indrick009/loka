# idia Prestation de service — plan (4 Dec 2026)

One domain, « Prestation de service », decided by the product owner on 4 Dec
2026. It holds a **catalogue of services** that can be added, activated and
deactivated without a deploy; Design and Places are the first two. It follows the
Rencontre v2 architecture: the code decides WHAT is true and allowed, the AI
says HOW (skill `kora-ai-decides`).

## 1. Design (internal service)

A client asks for anything graphic: a flyer, a restored photo, a wedding or
funeral programme, a poster…

1. idia helps the client say what they need: the texts, the date, the photos to
   use, the style. It asks only what is missing.
2. idia states the price: one global price for any request, **500 FCFA**
   today, read from `shared/domain/pricing.py` (`PRICES__DESIGN_REQUEST`) and
   never written in a sentence.
3. The client pays first (Fapshi, as the contact unlock). Nothing is sent to a
   provider before the payment settles.
4. The request goes to **every** registered design provider, without the
   client's number.
5. Each provider sends the file to idia, never to the client.
6. For **24 hours**, idia keeps the proposals that arrive, up to **4**. Each is
   shown to the client as a **preview**: lower resolution, with an « idia »
   watermark. The code makes the preview; the original stays stored.
7. The client **must choose** one. idia then sends the original in full
   quality, **as a document**, so WhatsApp does not compress it.
8. Only the chosen provider earns: **50 %** of the price, idia keeps 50 %
   (`PRICES__DESIGN_PROVIDER_SHARE_PERCENT=50`). For now **no money is paid
   out**: it stays in the account, and what each provider is owed is only
   recorded (a ledger line per chosen proposal).

**At launch, the owner is the first provider and the support.** He always
answers, so a request never ends without a proposal. No refund path is needed
yet. A refund or credit rule must be decided before other providers carry
the service alone.

Providers register on WhatsApp, as restaurants do. They must be told at
registration that only the chosen proposal is paid.

## 2. Places (external, « like Google »)

A client asks for a place: « un endroit chic pour travailler avec mes
partenaires ».

- idia searches its own base. If it finds places, it proposes them. If not, it
  says honestly that it has nothing yet.
- Either way, idia invites the client to come back and share their experience
  and, if possible, the location, to help the next person.
- The base is filled by **members' shared experiences and by venue managers**,
  who can register their place on WhatsApp.

## Structure

One bounded context, `services` (« Prestation de service »), shaped as `dating`.
A `Service` catalogue entry (key, names, kind `INTERNAL` or `EXTERNAL`, price
key, active) decides what idia offers: a deactivated service is never
proposed, and a new one is a catalogue entry plus its flow. Inside it:
`domain/` (aggregates, ports), `application/` (commands and queries returning
typed results), `conversation/` (the agent's tools and the conductor),
`presentation/` (exact copy only where the skill allows: amounts, the delivered
file). Conversation reaches it through ports; no other domain imports it.

| Part | Aggregates | Exact copy |
| --- | --- | --- |
| design | DesignRequest (brief, paid, deadline, status), Provider, Proposal (original key, preview key, provider), Choice | the price, the delivered file |
| places | Place (name, kind, location, tags), Experience (member, text, rating, location) | none |

## Steps

1. ✅ The service catalogue (add, activate, deactivate) and the Design domain, store and migration; prices in `pricing.py`. Done 4 Dec 2026: `bounded_contexts/services`, migration `f1a2b3c4d5e6` (design and places added switched off), owner's tool `python -m loka.interfaces.cli.services list|add|on|off|provider|owed`.
2. ✅ Design: the client's brief and the payment (agent + Fapshi). Done 4 Dec 2026: flow `SERVICE_REQUEST`, `services/conversation` (spec, tools, turns — one model call per message once a request is open), the service agent, payment purpose `SERVICE` settled by `interfaces/workers/unlock_payments`. Tools checked on the test database; the agent's conversation to be replayed once ChatGPT is back.
3. ✅ Design: providers — registration, dispatch, receipt of files. Done 5 Dec 2026: once paid, `services/conversation/dispatch` sends every active provider the request card (reference D-XXXX, the need, the deadline, his share; never the client's number) then the client's photos, and steers his thread onto the request unless he is answering another question. Flow `SERVICE_PROVIDER` (`provider_turns`): a designer joins on WhatsApp and waits for the owner (`services providers`, then `services provider PHONE` lets him in), since providers receive the clients' photos; he sends an image or a PDF, the reference in the caption or the request his thread was steered onto; one per provider, four at most, within 24 h. The preview is made at step 4 (`preview_key` empty until then). Known limit: a file sent while his thread is on another domain's question goes to that domain.
4. ✅ Design: preview with watermark, the choice, delivery as a document. Done 5 Dec 2026: `services/infrastructure/preview` reduces an image (or a PDF's first page, `pypdfium2`) to 640 px and marks « idia » across it; the client gets each preview numbered, his thread steered onto his request; an unreadable file is asked again. The agent's tool `choose` (his own words, as a payment; by rules a bare number) records the provider's 50 %, then `delivery` sends the original as a file (`document_name` on the send event, both gateways and the Cloud API), tells the chosen provider his share and the others that another was taken. The gateway must be redeployed for documents (step 7).
5. ✅ Places: domain, store, search, the « nothing yet » answer. Done 5 Dec 2026: `domain/places` (Place, Experience, the matching rule), tables `places` and `place_experiences` (migration `a2b3c4d5e6f7`), flow `PLACE_SEARCH` answered by the places agent (one call per message; tool `search(what, city)` over idia's own base, never a place from the model's memory; an unknown city is refused, never replaced), by rules without a model; the owner may add a place by hand (`services place`). Places stay switched off.
6. Places: sharing an experience and a location; venue registration.
7. Replay test on the isolated stack, then deploy.

## After Prestation de service: the AI leads everywhere (decided 5 Dec 2026)

Audit of 5 Dec 2026: the AI leads (an agent with tools writes the reply) in the
welcome and general questions, the tenant search, the food search, Rencontre,
the client's side of Prestation de service and every plugged form. Elsewhere the
code leads and the voice only rewrites its sentences. To convert, in this order,
once steps 5 to 7 are done:

1. the restaurateur (menu and dishes published every day);
2. the landlord (listing, then choice, negotiation, payment after the list);
3. the provider of Prestation de service.

Car booking and Found come later (Found keeps its human validation). Exact copy
— cards, menus, amounts, payments, released numbers, relayed words, the minor
refusal — stays exact.

## Open points

- The refund or credit rule once the owner no longer covers every request.
- When and how providers are paid out (nothing is sent for now).
