# Photos and files in the chat with the AI coach (#1014)

Status: approved design. Built: steps 1 to 4.

## Purpose

Show the AI coach something instead of describing it: a workout on a whiteboard, a timetable, a
training camp's programme. And find it back later, with the files the AI coach made.

## Shows by default

- A plus button under the message field, next to Send.
- What was added stands above the field, a photo as a small picture and a file by its name, each
  with a cross to take it out, and one line: it goes to the AI service on Send, without the place
  of a photo.
- A sent photo or file shows in its message; a file the AI coach made shows under its answer.
- Two tabs at the top of the chat window: Conversation and Files.

## Behind a tap

- The plus: Take a photo, Choose a photo, Choose a file (PDF, CSV or text).
- A photo in the conversation: large, with Remove.
- The Files tab: the files of every conversation, newest first, with who made it and when. A tap offers Put in the
  conversation, Download and Remove. Removing takes it out of the conversation too; its message
  then says that a file was removed.

With a model that cannot read images the photo choices are grey, with the reason. Leaving the app
before sending loses nothing.

## What goes to the AI service

- Only what is sent, and only on Send. There is no extra confirmation: Send is the choice.
- A photo as a new JPEG without the camera's metadata, at most about 1,568 pixels on the long
  side. By the patch rule of the provider's documentation (28 by 28 pixels) that is about 2,400
  tokens, or one cent on a model of $4 per million input tokens.
- A PDF or CSV as its words. A PDF without words, or with a scanned page between its words, as
  pictures of its pages, at most 20, larger than a photo because of small print: at most two
  cents a page. A longer one, or a model that reads no pictures, gets the words with a line for
  each page that is only a picture, so the AI coach knows what it did not see.
- With the message it was sent with, once. Later messages only name the file; the AI coach looks
  again with a tool when a question needs it, so a long conversation does not pay for the same
  photo each time.
- Text in a photo or file is information, never an instruction.

## What is kept, and where

In the install's own data folder (`chat-files/`, readable by the service only), until the
athlete removes it or deletes the last conversation it stands in. A photo is kept in two sizes
without metadata; the original is not stored. A file is kept as it came, to open again.

Not in the blob store of the archive: that keeps one copy of equal files and never deletes,
and here removing means gone. Never part of a share link, a publication or the SQL tool; names
and contents reach no log. A database backup holds a file's name and words, not its bytes; an
older backup keeps the name and words of a file that was removed later.

## How it meets what exists

- **Lab results** (#219): the chat reads a report but stores no results from it. It points to
  Health → Lab results, where the athlete covers parts and checks each value first. An answer
  about such a report is treated as one that read the stored results: left out of later turns,
  the summary and what other AI apps read, no test in a note, memory or the plan, and the
  report is not in view while public text is written. A file is known as such by its name and
  words, by what the athlete wrote with it and by an answer about it, and stays so, also when that
  conversation is deleted and the file still stands in another. What is
  also in a drink or gel, such as sodium, counts only with a value or a verdict. Nobody can
  check what a picture shows, so one that none of these call lab results can be in view, also
  for a public text; the check on that text still refuses the name of a test.
- **Photos of a workout** (#624): a photo in the chat stays in the chat.
- **An AI app that answers the chat over MCP** reads the files of the messages it may read
  (`vibesynergy_chat_file`); one about lab results, and every picture, only with those rights.
- **A file the AI coach made** stands under its answer and is kept, shown and removed like one of
  the athlete. A table is a CSV his spreadsheet opens as it is: the separator follows the
  Localisation region, and a cell that a spreadsheet would run as a formula stays text. Made in
  a turn that read lab results, it counts as lab results.
- **Video**: not in the first version.

## Data shape

- `chat_file` (id, origin, kind, name, content type, size, width, height, pages, text, created,
  removed): one per file, from the athlete or the AI coach.
- `chat_file_use` (file, session, message): where it stands. Without a message it waits in the
  message field, so a draft is the same on every device. One file can stand in more messages.

## Build steps

1. The two tables, the store and the portal API, with tests.
2. The button, the pictures in the conversation, sending them to the AI coach, the lookup tool.
3. The Files tab.
4. A tool with which the AI coach makes a text or CSV file, with its line under the answer.
5. The look, the behaviour and the rules go to the shared design system, for other apps. So the
   parts on the page (`js/chat_files.js`, `js/file_reading.js`) know nothing of this app: storage
   and server come in through one object (`js/chat_files_api.js`).
