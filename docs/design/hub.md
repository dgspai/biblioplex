# Hub: sharing cards between decks

**Status: approved on 2026-12-26. Nothing is built.**

The Hub is a page, opened from Decks, for decks that share cards instead of each having its own copies. It says
which cards are shared, which mark each one carries, and what to change on the real cards when a deck is added,
updated or removed.

Commander is the focus, but nothing here depends on it: a pool can hold decks of any format, or of several.

## Names

| Name | Meaning |
|---|---|
| **Hub** | The page |
| **Pool** | A group of decks that share cards, and the box that holds those cards |
| **Shared card** | Used by two or more decks in the pool. Kept in the pool box, marked for each of them |
| **Solo card** | Used by one deck in the pool. Kept in that deck's box, unmarked |
| **Missing card** | A deck needs it and there is no copy left for this pool |
| **Ready deck** | The one deck of a pool that is put together to play |
| **Spare copy** | Owned, but no pool needs it |
| **Mark** | A spot (1 to 56) and a stroke (`\|`, `—`, `(` or `)`). It stands for one deck |

## Main path

**Add a deck**

1. Build the deck as today, then choose **Add to pool**.
2. The Hub suggests a mark and a pen colour. The user can change both.
3. It shows the size of the job before anything is saved: marks to draw, cards to move, cards missing.
4. The to-do list says what to do with each card:

| The card is | To do |
|---|---|
| In the pool | Add the mark |
| In another deck's box | Move it to the pool and draw both marks |
| In the collection | Put it in this deck's box, unmarked |
| Missing | Buy it, or change the deck |

5. **Done** records that the real cards now match.

**Update a deck**

1. A pool keeps the version of each deck it was last given. When a deck gets a new version with different
   cards, the Hub shows a notice: "Tivit has a new version: 4 cards to update", with **Review** and **Later**.
2. **Review** shows the changes. **Update pool** accepts them and fixes the to-do list to that version, so
   further edits cannot change it halfway. A newer version gives a new notice after **Done**.
3. **Later** leaves a badge. The pool keeps using the version it has.
4. The to-do list names the card, the box and the marks:

| Change | To do |
|---|---|
| Added, already in the pool | Add the mark |
| Added, solo in another deck | Move it to the pool and draw both marks |
| Added, not used in this pool | Put it in the deck's box |
| Removed, two or more decks still use it | New inner sleeve with only their marks |
| Removed, one deck still uses it | New unmarked sleeve, move it to that deck's box |
| Removed, no deck uses it | New unmarked sleeve if it was marked, back to the collection |

**Remove a deck** gives the same list as removing all its cards.

**Switch decks**

1. One deck of the pool is marked as ready.
2. **Switch** to another deck of the same pool lists what to do:

| The card is in | To do |
|---|---|
| Both decks | Keep it in the deck |
| The ready deck only, shared | Take out, to the pool box |
| The ready deck only, solo | Take out, to its deck's box |
| The new deck only, shared | Add, from the pool box |
| The new deck only, solo | Add, from the new deck's box |

3. Basic lands show how many to add or take out of each.
4. **Done** makes the new deck the ready one.

Taking the ready deck apart gives the same list with no new deck. Without a ready deck, **Switch** lists all the new
deck's cards.

## Rules

**Pools and decks**

- There can be several pools. The main one opens first.
- A deck is in one pool or none, and the user picks which decks go in.
- A deck to keep whole, such as a precon, can have a pool of its own: all its cards are solo.
- A sideboard counts as part of the deck, except in Commander, where it is ignored.
- Deleting a deck that is in a pool warns first.

**Copies**

- A pool needs as many copies of a card as the deck that uses most of them: one for most cards, five Islands if
  its decks run 2, 3, 4 and 5.
- Shared and solo are decided for each copy. The first copy is for every deck that uses the card, the second for the
  decks that use two or more, and so on. A copy that only one deck needs is solo: unmarked, in that deck's box.
- Lists say how many copies: "add the mark to 2 of the 4 copies".
- The tables under **Main path** apply to each copy. Going from 2 copies to 4 is two cards added; from 4 to 2, two removed.

| Lightning Bolt | Needs | Copy 1 | Copy 2 | Copies 3 and 4 |
|---|---|---|---|---|
| Modern deck | 4 | Mark | Mark | In its box, unmarked |
| Pauper deck | 2 | Mark | Mark | |
| Commander deck | 1 | Mark | | |

- Each pool needs its own copies. Missing and spare are counted across all pools. Decks outside pools are not
  counted.
- Any printing counts.
- Basic lands are not marked. They stay in one stack, and the Hub shows how many of each to keep.
- A commander is shared like any other card, with one copy. It always carries its own deck's mark, even when it is
  solo, and the Hub shows which deck it leads.

**Marks and colours**

- No two decks in a pool have the same mark.
- The suggested mark is the first free one for the deck's colour identity, in the order used by the stencil.
  A deck without a commander uses the colours of its cards.
- The suggested colour follows the deck's archetype: aggro red, midrange orange, combo yellow, control violet.
  It is only a suggestion.
- Once **Done** is used, a deck's mark and colour are fixed while it stays in the pool. Moving to another pool keeps
  the mark if it is free there.
- Marks are optional. Pools, boxes and moves work without them.

**Ready deck**

- A pool has one ready deck or none.
- While a deck is ready, every list says which of the cards it names are in that deck.
- For a second deck at the same time, the Hub lists its cards that are in the ready one. Two full decks every time need
  two pools.

**To-do lists**

- They compare with the last **Done**, so several versions in a row give one list with the final difference.
- Cards can be ticked while working. Ticks only keep the place; **Done** is what saves.
- Missing cards do not block **Done**. They stay on the list until a copy is owned.
- The last **Done** can be undone.

## Pages

- **Hub**: the pools, each with its decks, its counts, and a badge when something needs updating.
- **Pool**: its decks with mark, colour and state (**Not marked**, **Marked**, **N changes**), then the lists:
  shared, solo, missing, basic lands. It shows the ready deck, with **Switch**.
- **To-do**: used with cards and a pen in hand, so it has to work well on a phone.

## Check against real decks

Five current decks in one pool, counted on 2026-12-26: 500 deck slots need **344** cards. That is 77 shared cards
carrying 217 marks, 14 shared basic lands and 253 solo cards. Nothing is missing, and 63 owned copies become spare,
16 of them basics.

Because decks share cards, usually only one deck per pool can be ready at a time. Switching from Aminatou to Tivit
keeps 46 cards, moves 23 to or from the pool box, and swaps the solo cards as stacks. Very different decks keep far
fewer: Aminatou to Karn keeps 8.

## Plan

The aim is to replace the current system, where a shared card has one mark and every other deck holds a placeholder
that is swapped by hand. The slow part is hunting for cards one at a time. The marks are tested before the Hub is
built, because a few decks can be marked from a plain list.

1. Print the test strip and try the pens on a sleeve: does the ink rub off, and can it be read? Then print the stencil.
2. Pick three decks that are played but rarely change, and that share a good number of cards. With only two, every
   shared card carries both marks, so telling the marks apart is never tested. Mark them from a list made from
   the saved decks. A deck outside the trial that uses one of those cards keeps its placeholder, which now points to
   the pool.
3. Switch between them a few times, and time it against the current system.
4. Work the changes below into this spec, then build the first two steps of **First build**.
5. Test the Hub with the same three decks, then try a new deck as a trial.

## Agreed, not yet in the rules above

- **Storage**: the pool is one big box (a Gamegenic Game's Lair 600+) with a section for shared cards, one for each
  deck's solo cards, and one for basic lands. There are no deck boxes. It will probably go to game night, so
  switching has to be fast at the table.
- **Ready decks**: more than one. Two AFIING 200 boxes hold two decks each, precons included. The Hub shows which cards
  two ready decks both need.
- **Trial deck**: a new deck borrows cards without marks and without changing the other decks. The Hub gives a pull
  list. **Keep** makes it a normal deck, with a mark; **Drop** gives a list of where each card goes back.
- **While building a deck**: each card shows whether it is in the pool, used by another deck, or free.
- **Order**: marks, Switch, trials and seeing where cards are come first. New-version notices and ready decks come
  next. Several pools, colour suggestions and undo can wait.

## First build

1. One pool: add a deck, its mark and colour, the to-do list and **Done**.
2. The ready deck and **Switch**.
3. The notice for a new deck version, and updating the pool with it.
4. Several pools, moving and removing decks, and undo.

## Later

- Looking up a card to see its box and marks
- Printing or copying a list
- Lending
- Suggesting which decks should share a pool

## For the plan

- Store how many of each card a deck needs, never a yes or no, and read the deck's format to decide whether its
  sideboard counts.
- Decklists are stored per version, so a pool can keep a version number for each deck and work out the lists from it.
  Missing cards and undo need a little more stored.
- The order of the 56 spots exists only in the stencil's `generate.py`. The app needs its own copy.
- How to guess a deck's archetype. If there is no good way, ask the user and suggest nothing.
- The first trial should go through an update as well as an add, before a whole pool is marked.
