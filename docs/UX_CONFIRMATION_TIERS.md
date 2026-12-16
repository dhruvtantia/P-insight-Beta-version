# Destructive-action confirmation tiers

Source of truth in code: `frontend/src/lib/confirmPolicy.ts` (`ACTION_TIERS`). Keep this table in step with it.
The owner asked for "1 in 4 confirmations to be hold-to-confirm". That is **not** random: the actions that cannot be restored use press-and-hold; recoverable ones use the normal dialog.

| Tier | Meaning | Confirmation | "Don't ask again" |
|---|---|---|---|
| `hold` | Cannot be restored | Dialog with a press-and-hold button (1.5 s) plus a type-the-name alternative | Never offered |
| `confirm` | User can re-add or re-upload | "Are you sure?" dialog | Checkbox "Don't ask again for deletions" |

## Current actions

| Action id | Where | Tier |
|---|---|---|
| `portfolio.delete` | My Portfolios > Delete | hold (type the portfolio name as the alternative) |
| `account.delete` | Account > Delete your account data | hold (hold Space or Enter on the button; the existing "I understand" checkbox must be on) |
| `watchlist.remove` | Watchlist trash icon | confirm |

Not wired because the UI does not exist yet: removing a single holding (holdings come from uploads), deleting a snapshot (`SnapshotSummaryCard` has an unused `onDelete`). When added, snapshot delete is `confirm`; a holding removal that is overwritten by the next import is `confirm`; anything with no undo is `hold`.
Simulator "remove" rows are a sandbox change, not a deletion, and need no confirmation.

## Accessibility of hold-to-confirm

- Pointer: press and hold; release, leave or blur cancels. Keyboard: hold Space or Enter; keyup or blur cancels.
- Hint text "Press and hold for 1.5 seconds" is tied to the button with `aria-describedby`.
- No-hold alternative: type the portfolio name and press the "(typed)" button.
- The fill is a progress indicator, so it still shows under `prefers-reduced-motion`.

## Preference

Stored in `localStorage` as `p-insight-pref:skip-delete-confirm:<user id>`. Sign-out (`endSession` in `AuthContext`) clears it via `clearPrivateState(true, true)`. A page reload does not. It can be switched back on at Account > Confirmations. Only `confirm`-tier actions honour it.
