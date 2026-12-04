---
name: kora-ai-decides
description: >-
  The rule for every word Kora (idia) sends: the code decides WHAT is true and
  allowed, the AI decides HOW to say it, in the member's own language and
  register. Covers which mechanism to use (an agent's own reply, a voiced
  platform sentence, a voiced notice), the short list of texts that stay
  exact, and the mistakes already made in production (a person shown twice,
  information asked again, a stock caption under a sticker, « tu » to someone
  who says « vous »). Use this skill before writing or changing ANY text a
  user can read: a reply, a question, a reminder or nudge, a notification to
  another member, a fallback, a sticker or photo send. Use it too before
  adding a rule, a regex or a template to fix a conversation, and when the
  journal shows a repetition, a question already answered, or a reply in the
  wrong tone or language. Read it in full first: these rules come from real
  members' conversations, and the product owner rejected the patch-rule route.
---

# Kora: the AI decides, the code guards

The product owner's decision (27–29 Nov 2026, confirmed 1 Dec 2026): « même
route… tout configurer » was rejected. idia must read the whole situation and
answer like a person. Every hard-coded sentence is a place where it stops
doing that. On 1 Dec 2026 the owner asked: « est-ce qu'on est encore en train
de coder des textes en dur au lieu de laisser l'IA gérer ? ». The answer must
stay **no**.

## The split

| The code owns (exact, never left to the model) | The AI owns (written fresh, every time) |
|---|---|
| What is true: stored facts, the person proposed, the menu, availability | How it is said: words, tone, register, language |
| What is allowed: hard filters, one person at a time, a yes only on the member's own words, no contact before a paid match | What to say first: reacting to a remark, answering a question, then coming back |
| Amounts and prices (only from `shared/domain/pricing.py`) | Grouping questions, rephrasing after a misunderstanding |
| When something happens: nudges, reminders, timeouts | Which sticker or expression fits, when one does |

The code says **what to say** (« remind them that Duclair is waiting for
their yes or no », « ask the price of these two dishes »). The model says it.

## Choose the mechanism, in this order

1. **An agent writes the reply itself.** The dating agent
   (`dating/infrastructure/dating_agent.py`), the idia agent
   (`ai/infrastructure/agent/idia_agent.py`), the form agent
   (`ai/infrastructure/agent/form_agent.py`) and the talk agent
   (`dating/infrastructure/talk_agent.py`) choose and write. Their tools
   enforce the invariants: the model asks for an action, and the code accepts
   or refuses it. A new behaviour is a **tool or a fact given to the agent**,
   not a sentence. Example: refusing a person goes through `answer_proposal`,
   and the conductor checks that the quote really appears in the member's
   message.
2. **A domain turn returns a voiced sentence.** `say(text)` in
   `conversation/application/plugs/forms.py` is voiced by default
   (`voiced=True`). The outbound worker rewrites it in the user's register
   (`VoicePlatformReplyUseCase`, `conversation_voice.py`) and checks that no
   number was lost or invented. If the rewrite fails, the sentence goes out
   as written. Write that sentence as plain content, not as polished copy.
3. **A notice idia sends on its own** (a reminder, news about another member):
   `desk.notify(..., voiced=True)`. It travels with `answering=WRITES_FIRST`,
   so the voice writes it fresh from the member's own lines in the thread. A
   line that introduces a card (« Bonjour 💛 une nouvelle personne pour
   toi ») is its own voiced notice. The card follows exactly, a few seconds
   later (`delay_seconds`), never glued to the line.
4. **Exact copy** (`voiced=False`, or a notify without `voiced`) is only for
   the list below.

### What stays exact, and nothing else

- The **card of a person**: `presentation/exact.card` (first name, age, profession,
  city). It is data, and the member must see it unchanged.
- A **menu, a list of dishes, of lodgings or of departures** with their
  prices, and any **amount to pay**.
- A **contact or location** revealed after payment, and a **ticket
  reference**.
- **Legal and consent notices**: the photo rule (« pas générée par l'IA…
  suppression du compte ») and the consent to the face analysis.
- A **recap the user must check word for word** before confirming.

Anything else that is exact must be justified in a comment, with the date
and the reason. « It is simpler » is not a reason.

## Where it lives (Rencontre, architecture v2 — the model for every domain)

- `dating/application/` — the rules as commands and queries returning typed
  results (`results.py`, `matchmaking.py`); never a sentence.
- `dating/conversation/agent_actions.py` — the agent's tools: they call the
  application and report facts (`a_dire`) the agent says in its own words.
- `dating/conversation/conductor.py` — one model call per message; without
  the model, the same tools by rules and `presentation/fallback`.
- `dating/conversation/notice_writer.py` — what idia says on its own, written
  by the agent from the member's situation; names and numbers checked.
- `dating/presentation/` — `exact` (never rewritten), `notices` and `replies`
  (content for the voice), `talk` (the talk between members), `fallback`.
- `shared/domain/knowledge/voice.py` — register, language, style, expressions
  and stickers, read by every agent; `ai/infrastructure/agent/base.py` —
  how every agent is built and run.

## Rules, each paid for in production

1. **Never write a new fixed sentence for a situation.** Give the fact to
   the AI instead.
   - 1 Dec 2026: `prices_of` and `still_awaits` were first added as
     verbatim text. They are now voiced.
2. **Never fix a conversation with a regex or a patch rule.** Give the model
   the context it lacked. Regex cues only open a domain, and they are a fast
   lane, not the reader.
3. **The model must see everything already known.** Private context keys
   (`_…`) are stripped from prompts by `public_known_facts`, so pass on
   purpose what matters.
   - 1 Dec 2026: Kerane had a published dating profile but was read as
     SUPPORT. `_memory` never reached the reading model. It now gets
     `earlier_tasks`.
   - 2 Dec 2026 (replay): Hermann's wish « belles filles » and his
     « Physique » were answered « je ne peux pas organiser une rencontre avec
     une adulte », five times. The model did not know that everyone is an
     adult checked by the code. The fact now sits in the dating agent's rules.
     A false refusal is missing context, never a reason to add a filter.
4. **Never ask for what was already given.** Check the stored facts and the
   thread before asking. Ask the missing fields of a group in one sentence
   (`FormField.together`, housing `_GROUPS`).
   - 1 Dec 2026: the form agent was shown a field format as raw JSON
     (`{"type": "integer"}`) and recorded that object as the age.
     « 30 a 33ans » was then asked twice more. Formats are now given in words
     (`_format` in `form_agent.py`), and a copied format is refused.
   - 1 Dec 2026: Caroline named her dishes without prices and was asked the
     whole menu again. The code now passes the narrowed question (the price
     of those dishes), voiced.
5. **Never show the same person twice.** Before any proposal or reminder,
   check what the member is already looking at (`PROPOSED_KEY` in their
   session, `desk.shown`). A reminder about a person already shown is one
   voiced line, never the card again.
   - 1 Dec 2026: Duclair's card reached the same member at 05:53 and again
     at 08:02, from the nudge in `interfaces/workers/dating_nudges.py`.
   - 1 Dec 2026: Serena's card was sent twice when a sticker followed the
     text (`_propose` in `dating/conversation/turns.py`).
6. **A sticker or a photo sent alone has no caption.** An empty `text` with
   a `media_object_key` must never fall back to a template.
   - 1 Dec 2026: « C'est bien noté. Continuez quand vous voulez… » went out
     under Duclair's sticker.
7. **Mirror the register.** Use « vous » with someone formal, « tu » with
   someone who says « tu » or writes casually, and « tu » when you cannot
   tell. A business's automatic greeting is not the person's register. The
   « always tu » of 25 Nov 2026 is **revoked**: the owner said on 1 Dec
   2026, « s'il est formel on reste formel, s'il nous tutoie on tutoie ».
   The rule lives in `PERSONA` (`prompts/persona.py`) and in each agent's
   instructions. Change all of them together.
8. **Answer in the member's language.** English gets English, including
   holding texts, fallbacks and apologies. Every fallback that cannot be
   avoided exists in `fr` and `en` and follows the session language. Pidgin
   is not used yet (owner, 29 Nov 2026).
9. **Local expressions and stickers come from the guides**
   (`shared/domain/knowledge/data/cameroon_expressions.json`,
   `stickers.json`, read through `speech.py`). Use at most one per message,
   only when the member's own tone allows it, and never as a caricature.
   Never hard-code one in a sentence.
10. **Never repeat a line idia already sent.** The voice rejects parrots
    (`parrots`), and the stuck guard rescues once, then holds. Do not work
    around either of them.
11. **A fallback is a last resort, not a design.** It exists so the member
    is never left without an answer when the model is down. Keep it short,
    neutral, in both languages, and never the normal path.

## Before you commit a change that sends words

- [ ] Is every new string either exact copy from the list above, or content
      that goes through an agent, `say(...)` voiced, or `notify(..., voiced=True)`?
- [ ] Does the model receive every fact it needs, including the member's
      earlier tasks and what they are already looking at?
- [ ] Could this message repeat a person, a question or a sentence already
      sent? Check the session context and the thread.
- [ ] Does it work for a formal French speaker, a casual one, and an English
      speaker?
- [ ] Does a media send without a caption stay without one?
- [ ] Are amounts read from `pricing.py`, never written in the text?
- [ ] `uv run ruff check src/loka` and `uv run mypy src/loka` pass (never
      `ruff format`).

## How to check it really works

- Read the journal (`logs/conversations.jsonl` on the server): every `out`
  line next to the `in` it answers, for each member, dated.
- To test a voiced text without writing to anyone, build the prompt with
  `build_voice_prompt(message=WRITES_FIRST or the member's message,
  platform_text=..., exchanges=[Exchange(speaker, text), ...])`. Call the
  model from the worker container and check `keeps_the_facts` and
  `parrots`. Try one casual thread and one formal one.
- Live tests only with the test numbers (692617975, 658528664). Write to a
  real member only with the owner's go.

## Related skills

`kora-conversation-engine` (the turn pipeline these rules sit on),
`kora-dating` (profile, matching and safety invariants), `kora-food`,
`kora-unlock-payment` (what is revealed after payment, always exact).
