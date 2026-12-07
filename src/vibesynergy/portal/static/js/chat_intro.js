// The introduction in an empty chat (a new session): what you can ask the AI coach, with
// examples. Fixed text from the catalogues, not written by the model, so it shows at once
// and also when the chat is off. Each example is a button that puts its text in the message
// field (it never sends); the field is only filled when it is empty.
import { t } from "./i18n.js";

// The content for a translator; `translate` is `t` in the portal and a stub in tests.
export function introContent(translate) {
  const tr = translate;
  return {
    lead: tr("Ask me anything about your training, your recovery and your plan. A few examples:"),
    groups: [
      {
        heading: tr("Today and this week"),
        examples: [
          tr("What should I do today?"),
          tr("I have no time on Wednesday, can that workout move to Thursday?"),
          tr("Make this workout shorter or easier."),
        ],
      },
      {
        heading: tr("Your workouts"),
        examples: [
          tr("How did my long run on Saturday go?"),
          tr("Compare this workout with the one from last month."),
        ],
      },
      {
        heading: tr("Recovery and health"),
        examples: [tr("How am I doing?"), tr("My knee hurts on the stairs.")],
      },
      {
        heading: tr("Races and plan"),
        examples: [
          tr("How should I approach my next race?"),
          tr("I am on holiday next week."),
          tr("What is my predicted time for the 10 km?"),
        ],
      },
      { heading: tr("Agreements"), examples: [tr("No intervals on Monday.")] },
    ],
    closing: tr("What you ask me to change, I do at once; you can always undo it. Ask the way you would text a coach."),
  };
}

// What pressing an example does: fill an empty field, leave typed text alone.
export function pickExample(current, example) {
  const empty = !String(current ?? "").trim();
  return { value: empty ? example : current, filled: empty };
}

function node(tag, className, text) {
  const n = document.createElement(tag);
  if (className) n.className = className;
  if (text !== undefined) n.textContent = text;
  return n;
}

// Builds the intro. With `input` null (no field to fill: the chat is off) the examples are
// plain text. Called once per empty log; nothing here touches the field while it has focus
// except an explicit press.
export function renderIntro(input, translate = t) {
  const content = introContent(translate);
  const root = node("div", "chat-empty chat-intro");
  root.append(node("p", "sub", content.lead));
  for (const group of content.groups) {
    const section = node("section", "chat-intro-group");
    section.append(node("h3", "chat-intro-heading", group.heading));
    const list = node("ul", "chat-intro-list");
    for (const example of group.examples) {
      const item = node("li");
      if (input) {
        const button = node("button", "chat-intro-example", example);
        button.type = "button";
        button.addEventListener("click", () => {
          const pick = pickExample(input.value, example);
          if (pick.filled) {
            input.value = pick.value;
            input.dispatchEvent(new Event("input", { bubbles: true }));
          }
          input.focus();
          input.setSelectionRange(input.value.length, input.value.length);
        });
        item.append(button);
      } else {
        item.textContent = example;
      }
      list.append(item);
    }
    section.append(list);
    root.append(section);
  }
  root.append(node("p", "sub", content.closing));
  return root;
}
