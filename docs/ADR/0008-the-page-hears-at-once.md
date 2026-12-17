# ADR 0008: The page hears of changes at once, and chats have names

**Decision.**
- The page waits on the server: `GET /wait` answers when the chat on screen changes or after 15 seconds,
  and the page asks again. Timed polls stay as the fallback. A held request passes through nginx and the
  tunnel as it is, with nothing new to keep alive.
- A conversation's record is read once and then only from where reading stopped; the page is sent only
  what it does not have.
- Each chat is named by one small request after its first finished answer (no tools, nothing saved),
  asked again only when the record has grown eightfold. `CONSOLE_NAMES=0` turns it off.

**Cost.** One request per open page is held for up to 15 seconds at a time. A name is the model's
reading of the chat: a label, not a record.
