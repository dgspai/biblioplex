# Hub: sharing cards between decks

**Status: approved on 2026-12-26, rules updated on 2026-12-28. The First build is built.**

The Hub is its own section, next to Decks, for decks that share cards instead of each having its own copies. It says
which cards are shared, which mark each one carries, and what to change on the real cards when a deck is added,
updated or retired.

It replaces a system where a shared card has one mark and every other deck holds a placeholder that is swapped by
hand. The slow part there is hunting for cards one at a time. A feature belongs here if it saves searching, or saves
work when building a new deck.

Commander is the focus, but nothing here depends on it: a pool can hold decks of any format, or of several.

## Names

| Name | Meaning |
|---|---|
| **Hub** | The page |
| **Pool** | A group of decks that share cards, and the box that holds them all |
| **Mark** | A spot (1 to 56) and a stroke (`\|`, `—`, `(` or `)`). It stands for one deck |
| **Shared** | The section for cards with the marks of several decks, and commanders |
| **Solo** | The section for cards with the mark of one deck only, with a divider for each deck |
| **Ready** | The section for decks that are put together to play |
| **Missing card** | A deck needs it and there is no copy left for this pool |
| **Spare copy** | Owned, but no pool needs it |
| **Retired mark** | The mark of a deck that was taken out of the pool. It stays on the cards. Another deck can take it, at the cost of new sleeves |
| **Version** | A saved state of the pool |
| **Draft** | A planned change to the pool, with its to-do list |

## The box

The pool is one box, a Gamegenic Game's Lair that holds 600 double-sleeved cards. It will probably go to game night,
so changing decks has to be fast at the table.

| Section | Holds | Arranged |
|---|---|---|
| **Shared** | Cards with several marks, and commanders | One group |
| **Solo** | Cards with one mark, each used by that deck | A divider for each deck |
| **Ready** | Complete decks | One after another |

- **Build a deck**: its Solo cards, and the cards with its mark from Shared.
- **Put it away**: commanders and cards with several marks go to Shared, the rest behind the deck's Solo divider.
- **Switch without the app**: keep the cards with the new deck's mark and take out the rest.

Two AFIING 200 boxes, for two decks each, are another place for ready decks when the big box stays at home.

## Main path

Every change to a pool is a draft. The to-do list is the difference between the draft and the current version, and
**Done** saves the ticked cards as the new version. The others stay on the list, so a long job can be done in parts.
A change that needs no work on any card is saved without a list.

**Add a deck**

A draft can hold several added decks. Each card is then handled once, with all its new marks.

1. Build the deck as today, then choose **Add to pool**.
2. The Hub asks for the mark and pen colour, with a free mark already chosen. Marks of current decks cannot be picked.
   A retired one can: the button says how many cards then need a new sleeve.
3. The draft shows the size of the job: marks to draw, cards to move, cards missing. It can be discarded.
4. The to-do list says what to do with each card:

| The card is | To do |
|---|---|
| In Shared | Add the mark |
| In another deck's Solo cards | Add the mark, move it to Shared |
| In the collection, without ink | Draw the mark, put it behind this deck's Solo divider |
| In the collection, with old ink | Add the mark, put it in Shared |
| Marked with a reused mark, and this deck does not use it | New inner sleeve with the marks of the decks that do |
| This deck's commander | Draw the mark, put it in Shared |
| Missing | Buy it, or change the deck |

5. **Done** records that the ticked cards now match.

**Update a deck**

1. A pool keeps the version of each deck it was last given. When a deck gets a new version with different
   cards, the deck list says "4 changes", and the deck and the builder's **Save** offer **Update**.
2. **Update** makes a draft fixed to that version, so further edits cannot change the list halfway. A newer version
   is offered after **Done**. Until then the pool keeps using the version it has.
3. Added cards follow the table above. For removed cards:

| The card | To do |
|---|---|
| Has ink, other decks still use it | New inner sleeve with only their marks, back to Shared |
| Has ink, one other deck still uses it | New inner sleeve with only its mark, to that deck's Solo cards |
| Has ink, no other deck uses it | Back to the collection as it is |

A swapped card needs a new sleeve because the deck is still in use, and its mark would bring the wrong card.
A single other deck keeps its mark, and the card stays in Shared, if the card is that deck's commander.

**Change a mark**

1. **Change mark** on the deck's page opens the same picker. The deck keeps the version it has in the pool.
2. Cards without the old mark just get the new one. For cards that have it, the user picks:

| Choice | To do |
|---|---|
| New sleeve | New inner sleeve with all its current marks. No old ink is left |
| Draw beside | Add the new mark. The old one stays, and a Solo card stays in Solo |

3. **Draw beside** comes first, because it costs no sleeves. The button shows the cost, counting only the cards that do not
   have that mark yet. The same stroke in another colour always takes new sleeves, because it would be drawn over
   the old one.
4. An old mark that stays on cards is treated like a retired one: another deck can take it, and changing back finds it.

**Retire a deck**

1. The cards no other deck uses go back to the collection as they are, from Solo and from Shared, and the Hub remembers
   their ink. The others stay, and keep the old mark. Nothing is drawn or re-sleeved.
2. Adding the deck again brings its mark back. Only cards that changed since then need work.
3. Once its cards are put away, a new deck can take the mark, with its pen colour. A card both decks use is then already
   marked. If the old deck is added again after that, it gets a new mark.

A new deck being tried out is an ordinary deck: mark it, and retire it if it does not work out.

**Switch decks**

1. **Switch** takes one ready deck apart and builds another deck of the same pool:

| The card is in | To do |
|---|---|
| Both decks | Keep it in the deck |
| The old deck only, from Shared | Take out, to Shared |
| The old deck only, one mark | Take out, behind its Solo divider |
| The new deck only, in Shared | Add, from Shared |
| The new deck only, one mark | Add, from its Solo cards |

2. **Done** makes the new deck the ready one.
3. A deck can be ready without all its cards, because another ready deck has them or their marks are still to do. It
   says "83 of 100", and **Complete** lists the ones it can take now.

Taking a deck apart gives the same list with no new deck, and building one gives it with no old deck.

## Rules

**Pools and decks**

- There can be several pools. The main one opens first.
- A deck is in one pool or none, and the user picks which decks go in.
- A sideboard counts as part of the deck, except in Commander, where it is ignored.
- Deleting a deck that is in a pool warns first, retires its mark, and lists the cards to put away. A ready deck
  has to be taken apart first, the same as before **Retire**.
- A deck has the same name everywhere, also after it is renamed.

**Copies**

- A pool needs as many copies of a card as the deck that uses most of them: one for most cards, five Islands if
  its decks run 2, 3, 4 and 5.
- Each copy is decided on its own. The first copy is for every deck that uses the card, the second for the decks that
  use two or more, and so on.
- Every row in the Hub is one real card, with its own marks and tick. Of five Islands where Tivit needs 3 and Urza 5, three
  rows have both marks and two only Urza's.
- The tables under **Main path** apply to each copy. Going from 2 copies to 4 is two cards added; from 4 to 2, two
  removed.

| Lightning Bolt | Needs | Copy 1 | Copy 2 | Copies 3 and 4 |
|---|---|---|---|---|
| Modern deck | 4 | Mark | Mark | Mark, Solo |
| Pauper deck | 2 | Mark | Mark | |
| Commander deck | 1 | Mark | | |

- Each pool needs its own copies. Missing and spare are counted across all pools. Decks outside pools are not
  counted.
- Any printing counts, in any language and condition. The Hub says which ones are owned of a version, but not which of them is
  in a sleeve. The Hub suggests which version goes in each sleeve: the one with most copies owned, then the
  newest. The user can pick another owned one at any time. The marks are on the inner sleeve, so nothing is drawn.
- **Done** saves the version with the copy. It changes only when the user picks another, or when that one is sold.

**Ink**

- Every card has ink, basic lands included, so a deck can be taken apart or built by eye, without the app.
- A card with one mark lives in Solo, and one with more in Shared, retired marks included. The one exception is a Solo
  card whose deck changed its mark: it stays in Solo. A commander always lives in Shared, and the Hub shows which deck
  it leads.
- A pool saved before Solo cards were marked shows them as to do.
- A card with ink carries the mark of every current deck that uses it. It may also carry retired marks.
- The Hub remembers every mark on each copy, retired ones included, also while the copy is in the collection. It
  forgets them when the card gets a new inner sleeve, and at the next **Done** for a card that is no longer owned. Until
  that **Done**, a card that comes back in a later import still has its marks, so an incomplete import costs nothing. The
  Hub cannot tell a card that was sold and bought again from the same card: a new one then needs its marks by hand.
- A card in the collection may have a mark that is wrong for a current deck. It gets its new inner sleeve when a deck
  brings it back.
- A pool saved when basic lands were only counted shows them as to do. Until then any deck can use them.

**Marks and colours**

- No two current decks in a pool have the same mark. A retired deck's mark is never suggested, only picked.
- The suggested mark is on a spot for the deck's colour identity: first the spots nobody uses, in the order of the stencil,
  because one mark on a spot is easier to read than two. Only when all of them are used does a spot get a second stroke, then a
  third. A retired deck's mark counts as used. A deck without a commander uses the colours of its cards. When every
  mark of the identity is taken, it is the nearest free spot.
- The pen colours, how many and which, are set in Settings. A new pool starts with those, and can then change its own.
  They start as red, orange, yellow and violet. Changing the list does not change decks that are already marked.
- Later, the suggested colour follows the deck's archetype: aggro red, midrange orange, combo yellow, control violet.
  It is only a suggestion.
- Moving a deck to another pool retires the mark in the old one, and keeps the same mark in the new one if it is free there.

**Versions**

- A version records the decks in the pool, the version of each deck, their marks and colours, and the retired marks.
- Versions are kept in order, with no branches, because the real cards can only be in one state. The history shows
  what changed in each.
- A pool has one draft at a time. Discarding it warns first if any card is ticked.
- **Undo last Done** is for a mistaken **Done**: it removes that version and brings its list back with the ticks. It waits
  until the current draft is finished or discarded, and is not offered when a deck it would bring back was deleted.
  A deck that is still ready holds again what it held before.
- Going back makes a draft that leads to an earlier version, and **Done** saves it as a new one. Nothing in the history
  is lost. Ink cannot be erased: a deck that leaves this way is retired.
- Getting rid of one deck is **Retire**, not going back, which would also undo later changes to other decks.
- Which decks are ready is not part of a version. It can change several times a night. The Hub knows exactly which copies
  each one holds.

**Ready decks**

- Several decks can be ready. The Hub shows which cards two of them both need. For each one the user can use another
  copy, replace it, or leave it out.
- Every list says which of its cards are in a ready deck.
- When a ready deck gets a new version, **Done** puts its new cards straight into it, unless another ready deck has them.

**To-do lists**

- They compare with the last **Done**, so several deck versions in a row give one list with the final difference.
- Cards can be ticked while working. Ticks only keep the place; **Done** is what saves them.
- **Done** saves exactly the list and the ticks on the screen it was pressed on, also in Build, Switch and Take apart. When
  another device changed them, nothing is saved, and the list is shown again to check.
- A tick made without a connection stays on that device, which says so until it is sent. It never undoes a newer change
  from another device: that card keeps the newer change, and the page says it.
- A card of a ready deck is listed under that deck, because that is where it is.
- Missing cards do not block **Done**. They stay on the list until a copy is owned.
- A card that is no longer owned is missing at once, without a to-do. The next **Done** forgets its marks; until then an
  import that has the card again brings it back as it was.

**While building a deck**

- Each card shows where it is: Shared, Solo and whose, Ready and in which deck, free, or missing.
- The total shows how much of the new deck the pool already has, and **In the Hub** (`is:hub`) searches only its cards.
- **Add decks** shows how many cards of each deck the pool already has.

## Pages

The Hub has two menus, with the layout of Collection: a list, and the detail of what is selected. There is one pool for
now, so there is no pool picker.

- **Pools**: the pool and its decks with mark and state. A deck's detail has its mark among the faded ones of the others, its actions and how many cards it
  has in **Shared** and **Solo**. A count opens **Cards** filtered to it. Below is the
  deck's card list by type, one row per real card, and a card opens in **Cards**.
- **Cards**: every card of the pool with its marks, filtered by text, deck and section. The detail is one card drawn with
  all its marks at their spots, as an outline or over the card image, with where the card is and which decks use it. Both have
  the stencil's spot numbers around them. Marks still to draw have a dashed ring. A row in To do has all
  the marks its card will have, with the ones to draw stressed.
- **To do** is a switch in **Cards**, not a section: a section says where a card is, to do says it needs work, and a card
  can be both. It is used with cards and a pen in hand, so it has to work well on a phone.

- **Switch** is one list without ticks. Rows can be crossed out while moving the cards, only on that screen. In the list, red cards come out, then green cards go in, and each row has its sign and says
  where the card goes or comes from. A Solo stack is one row that opens. The deck choices show how many cards differ, with a swap as one change. The card
  detail repeats the move and steps to the previous and next card.

Every card list sorts by name, colour, type, mana value or number of marks, so it can follow the order of the box.
Several copies of a card are separate rows, numbered "2 of 5".

## Check against real decks

Five current decks in one pool, counted on 2026-12-26: 500 deck slots need **344** cards. Nothing is missing, and 63
owned copies become spare, 16 of them basic lands.

| Section | Cards | Marks |
|---|---|---|
| Shared: used by two or more decks | 86 | 242 |
| Shared: commanders, six because one deck has two | 6 | 6 |
| Solo | 252 | 252 |
| **Total** | **344** | **500** |

That leaves room for 256 more in the box.

Switching from Aminatou to Tivit keeps 46 cards and 4 basic lands, moves 25 to or from Shared, and swaps the Solo cards as stacks. Very
different decks keep far fewer, and are easier to have ready together: Aminatou and Karn have 8 cards in common.

## Plan

The marks are tested before the Hub is built, because a few decks can be marked from a plain list.

1. Print the stencil and the test strip, and try the pens on a sleeve: does the ink rub off, and can it be read?
2. Pick three decks that are played but rarely change, and that share a good number of cards. With only two, every
   shared card carries both marks, so telling the marks apart is never tested. Mark them from a list made from
   the saved decks. A deck outside the trial that uses one of those cards keeps its placeholder, which now points to
   the pool.
3. Switch between them a few times, and time it against the current system.
4. Correct this spec with what the trial showed, then build **First build**, one step at a time.
5. Test each step with the same three decks. In the end that includes updating one of them, and adding a new deck
   and retiring it.

## First build

1. One pool, with versions: add a deck, its mark and colour, the to-do list and **Done**.
2. Ready decks and **Switch**.
3. Retiring a deck, and adding it again.
4. Where each card is, while building a deck: **Shared**, **Solo · Tivit** or **Ready · Karn**. A free copy wins over one
   in a ready deck. Before the first **Done** it is where the draft will put the card.
5. Updating the pool when a deck has a new version.

Then: the history and going back, the cards two ready decks both need, several pools, and colour suggestions.

## Later

- Precons, and other decks to keep whole
- Trying a deck without marking it, if marking every new deck turns out to be tiring
- Printing or copying a list
- Lending
- Suggesting which decks should share a pool

## For the plan

- Store how many of each card a deck needs, never a yes or no, and read the deck's format to decide whether its
  sideboard counts.
- Decklists are stored per version, so a pool version can keep a version number for each deck and work out the lists
  from it. The marks on each copy have to be stored, because retired marks and new sleeves cannot be worked out from
  the decks. Missing cards need a little more stored too.
- The order of the 56 spots exists only in the stencil's `generate.py`. The app needs its own copy.
- How to guess a deck's archetype. If there is no good way, ask the user and suggest nothing.
