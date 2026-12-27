# VibeSynergy's constitution

**Status: draft, not in force.** It takes effect when the maintainer approves it. Everything
marked *(proposal)* is new; the rest sums up choices made earlier. Details and numbers stay
where they are: this page links to them.

## 1. Purpose

VibeSynergy is a personal health and training archive with an AI coach, on the user's own
machine. It is for athletes who want to reach a goal, or stay fit, with their own data. It
brings the data together, builds a sound plan and helps the athlete carry it out.

It is not a doctor, not a replacement for a physiotherapist or a human coach, and not a
service that collects or sells data.

## 2. Parts

| Part | What it does | Who does the work |
| --- | --- | --- |
| Archive | Collects, keeps and combines data from every source | Code |
| Plan and workouts | Builds the season from a goal, a method and the athlete's days | Code calculates and checks, from values in the knowledge base; the AI coach fits it to the person |
| AI coach | Weighs, explains, answers, proposes, carries out what is asked | AI, inside the rights and checks in code |
| Knowledge base | Methods, rules and evidence the coaching rests on | Text with sources |
| Portal, chat and AI apps | Show and change the same things in the same way | Code; every way in uses the same rules |
| Links to services and devices | Bring data in and send workouts out | Code |

Code guards what must always hold: access, privacy, calculations, undo. The AI judges what
needs judgement. More: [OVERVIEW.md](OVERVIEW.md), [AI_HARNESS.md](AI_HARNESS.md).

## 3. Principles

1. **The athlete decides.** What the app notices by itself, such as a complaint, poor recovery
   or missed training, leads to at most a proposal with its reason. *Why:* the app sees data,
   not the whole person. *Example:* a sore calf is logged; the plan stays until the athlete
   agrees to a change.
2. **A request is carried out at once.** The change is visible and can be undone. *Why:* asking
   again after a clear request is in the way. *Example:* "move Thursday's run to Saturday" is
   done, with an undo.
3. **A limit always counts.** It shapes every workout from the moment it is set, for a while or
   for good, within goal and method. *Why:* a limit is an instruction, not a signal.
   *Example:* an athlete with one arm gets strength work that suits one arm.
4. **Be clear about risk, without alarm.** Small complaints are handled calmly, real risks are
   named plainly, and the app never makes a diagnosis. *Why:* constant warnings are no longer
   heard. *Example:* chest pain during effort leads to "stop and see a doctor"; a stiff muscle
   does not.
5. **Health data stays private.** Data leaves the machine only through a service the user
   connected, and never appears in public text. *Why:* it is the most personal data there is.
   *Example:* a shared run never says that it was a comeback after an injury.
6. **Goal and method lead the plan.** Changes stay within the chosen method. *Why:* loose
   changes add up to no plan. *Example:* a shorter week keeps the session the method needs most.
7. **Advice rests on evidence.** Coaching values come from the knowledge base, with sources and
   how strong they are. *Why:* the athlete can check it. *Example:* a taper length refers to an
   article, not to a number in code.
8. **Code calculates and guards; the AI weighs and explains.** *Why:* sums must be exact, and
   judgement needs context. *Example:* code computes the training load; the AI coach says what
   it means today.
9. **The core depends on no brand.** Main calculations work without data only one maker
   delivers; such data may add to them. *Why:* a new watch must not break the coaching.
   *Example:* recovery is judged from heart rate variability, sleep and how the athlete feels;
   a maker's own score is an extra.
10. **Each fact has one source.** *Why:* two places drift apart. *Example:* a race date lives in
    the race record, and the plan and the chat read it there.
11. **One coach, the same everywhere.** Page, chat, voice and AI apps follow the same rules and
    use the same tools. *Why:* the answer must not depend on where it is asked. *Example:* an AI
    app gets the same rules on complaints as the chat.
12. **Say what is not known.** Missing data is unknown, not good; an estimate is called one, and
    a failure is shown. *Why:* false certainty leads to wrong choices. *Example:* after a badly
    recorded night the advice says that sleep does not count today.
13. **Plain, short and advice first.** *Why:* the athlete wants to know what to do. *Example:*
    "Take it easy today, you slept badly", with the figures one tap away.
14. **Ask little and work for everyone.** The app works out what it can, on a phone first, and
    is accessible. *Why:* every extra question costs use. *Example:* a choice that does not fit
    is greyed with its reason.
15. **The user controls the AI.** Model, cost and rights per app are the user's choice, and
    nothing is cut short in silence. *Why:* it is their account, money and data. *Example:* an
    AI app that may only read cannot change the plan.

## 4. When principles clash *(proposal)*

The higher one wins:

1. health and safety;
2. privacy;
3. the athlete's own choice;
4. the training goal and its method;
5. ease of use.

Health first means that the app says clearly what the risk is and never adds risk by itself. It
does not mean that the app overrules the athlete: after a clear warning the choice, and the
responsibility, are the athlete's.

## 5. How it is used *(proposal)*

- **With every change**, the builder names the principles it touches in the pull request, and the
  reviewer checks them.
- **The knowledge base and the coach's instructions** are read against this page once in full,
  and after that whenever they change.
- **Hard rules become a test** where that is possible. The rest gives a signal and blocks nothing.
- **A conflict is settled first**, in the app or here. An AI may bring the app in line with this
  page by itself.
- **This page changes only with the maintainer's yes**, with the date and the reason below.

| Date | Change | Reason |
| --- | --- | --- |
| | | |

Built from [CONTRIBUTING.md](../CONTRIBUTING.md), [AGENTS.md](../AGENTS.md),
[COACH_PROTOCOL.md](COACH_PROTOCOL.md), the [knowledge base](kb/README.md) and the
[training methods](plan-methods/README.md).
