# Hub: sharing cards between decks

**Status: approved on 2026-12-26. Nothing is built.**

The Hub is a page, opened from Decks, for decks that share one copy of each card. It says which cards are
shared, which mark each one carries, and what to change on the real cards when a deck is added, updated or
removed.

## Names

| Name | Meaning |
|---|---|
| **Hub** | The page |
| **Pool** | A group of decks that share cards, and the box that holds those cards |
| **Shared card** | Used by two or more decks in the pool. Kept in the pool box, marked for each of them |
| **Solo card** | Used by one deck in the pool. Kept in that deck's box, unmarked |
| **Missing card** | A deck needs it and there is no copy left for this pool |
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

## Rules

**Pools and decks**

- There can be several pools. The main one opens first.
- A deck is in one pool or none, and the user picks which decks go in.
- A deck to keep whole, such as a precon, can have a pool of its own: all its cards are solo.
- Sideboards are ignored. Deleting a deck that is in a pool warns first.

**Copies**

- A pool needs as many copies of a card as the deck that uses most of them: one for most cards, five Islands if
  its decks run 2, 3, 4 and 5.
- Each pool needs its own copies. Missing and spare are counted across all pools. Decks outside pools are not
  counted.
- Any printing counts.
- Basic lands are not marked. They stay in one stack, and the Hub shows how many of each to keep.
- A commander stays in its deck's box with only that deck's mark, as the legend. If another deck in the pool uses
  the same card, that takes another copy.

**Marks and colours**

- No two decks in a pool have the same mark.
- The suggested mark is the first free one for the deck's colour identity, in the order used by the stencil.
- The suggested colour follows the deck's archetype: aggro red, midrange orange, combo yellow, control violet.
  It is only a suggestion.
- Once **Done** is used, a deck's mark and colour are fixed while it stays in the pool. Moving to another pool keeps
  the mark if it is free there.
- Marks are optional. Pools, boxes and moves work without them.

**To-do lists**

- They compare with the last **Done**, so several versions in a row give one list with the final difference.
- Cards can be ticked while working. Ticks only keep the place; **Done** is what saves.
- Missing cards do not block **Done**. They stay on the list until a copy is owned.
- The last **Done** can be undone.

## Pages

- **Hub**: the pools, each with its decks, its counts, and a badge when something needs updating.
- **Pool**: its decks with mark, colour and state (**Not marked**, **Marked**, **N changes**), then the lists:
  shared, solo, missing, basic lands.
- **To-do**: used with cards and a pen in hand, so it has to work well on a phone.

## Check against real decks

Five current decks in one pool, counted on 2026-12-26: 500 deck slots need **344** cards. That is 77 shared cards
carrying 217 marks, 14 shared basic lands and 253 solo cards. Nothing is missing, and 63 owned copies become spare,
16 of them basics.

With one copy of each card, usually only one deck per pool can be built at a time.

## First build

1. One pool: add a deck, its mark and colour, the to-do list and **Done**.
2. The notice for a new deck version, and updating the pool with it.
3. Several pools, moving and removing decks, and undo.

## Later

- Build and put-away lists for one deck
- Looking up a card to see its box and marks
- Printing or copying a list
- Lending, and which deck is built right now
- Suggesting which decks should share a pool

## For the plan

- Decklists are stored per version, so a pool can keep a version number for each deck and work out the lists from it.
  Missing cards and undo need a little more stored.
- The order of the 56 spots exists only in the stencil's `generate.py`. The app needs its own copy.
- How to guess a deck's archetype. If there is no good way, ask the user and suggest nothing.
- First trial: two of the user's own decks, through an update as well as an add, before marking a whole pool.
