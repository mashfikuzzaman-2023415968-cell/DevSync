# DevSync components and screens (reference)

Read the section you need. Source of truth: spec §13.3–13.5, §13.9.

## Contents
1. Generic components and where they live
2. Domain composites (built in later phases)
3. Shell and navigation
4. Screen list by role
5. Wireframes for demo screens

## 1. Generic components (`frontend/src/components/ui`)

| Need | Use | Notes |
|---|---|---|
| Any action | `Button` | `variant`, `size`, `loading`, `icon`, `asChild` for links |
| Icon-only action | `IconButton` | 44 px, aria-label required |
| Labelled input | `Field` (input) or `FormField` + any control | hint, error (shakes once), required marker |
| Long text | `Textarea counter maxLength` | |
| Choose one of few | `RadioGroup` / `RadioGroup cards` / `SegmentedControl` | cards for role/answer choices |
| Choose one of many | `Select`; searchable: `Combobox` | |
| On/off | `Switch`; agreement: `Checkbox` | |
| Number in range | `Slider` with `format` | thumbs 28 px on touch |
| Container | `Card`, `CardHeader` | `interactive` for clickable cards |
| KPI | `StatCard` | count-up on first view |
| Status | `Badge tone`, `RiskChip severity`, `NewcomerBadge` | icon + text |
| Person | `Avatar name newcomer` | |
| Sections | `Tabs`, `Accordion` | |
| Confirmation | `ConfirmDialog` (`confirmText` for type-to-confirm) | |
| Side panel / phone sheet | `Sheet side="right"|"bottom"|"left"` | |
| Hints | `Tooltip`, `Popover` | |
| Row actions | `DropdownMenu` | "⋯" trigger |
| Feedback | `toast()`, `Alert` | |
| States | `Skeleton`, `EmptyState`, `ErrorState` | |
| Progress | `Progress`, `RingProgress`, `Stepper` | |
| Codes | `OtpInput` | paste + auto-advance |

Still to build when a phase needs them (from spec §13.3): data table (sticky header, sortable
whitelisted columns, card collapse on phones), MultiSelect (skills), date picker, pagination /
infinite list, timeline, rating stars (radio group), file dropzone, CodeMirror editor, countdown
timer, charts (line, bar, radar, donut with "View as table").

## 2. Domain composites (`frontend/src/components`)

Gantt (SVG; baseline vs forecast; critical path in danger; today line; zoom; keyboard-focusable
bars; table toggle) · DependencyGraph (layered DAG; critical edges emphasised) · KanbanBoard
(@dnd-kit, keyboard sensor, "Move to…" menu, long-press on phones) · ReputationPanel (six
meters + C/P + radar + evidence) · TeamCard · TeamComparison · FairnessDial (segmented 0..k +
cost of fairness chip after a run) · PrioritySliders (always total 100 %) · ConvergenceChart ·
RiskList · BudgetDonut · EscrowTimeline (Not funded → Funded → In review → Paid/Frozen) ·
SplitEditor (must total 100 %) · EvidenceList · WhyNotSelectedCard · CPMTable.

Built in Phase 9 (use these rather than new ones):
- **`KanbanBoard`:** `columns`, `readOnly` (the client: no handles or menus),
  `canMove(card)`, `refusal(card, target)`, `onMove({card, status, afterId, beforeId})`,
  `onRefused`, `onOpen`, `today`.
  - Keyboard: Space to lift, arrows to move, Space to drop.
  - Every card has a "Move to…" menu; a refused drop shows the reason.
  - On phones: column tabs and a 300 ms long-press.
- **`ScheduleView`** (List / Gantt / Table; phones default to List). `Gantt` takes `forecast`
  to draw the forecast bars next to the baseline.
- **`RiskList`:** severity, why and actions.
- **`BudgetDonut`:** client and admin only.
- **`Comments`:** `targetType` is `TASK`, `MILESTONE`, `CHECKIN` or `DISCUSSION_POST`; `people`
  are the mention choices; `canWrite`; `label`, `writeLabel`, `sendLabel`.
- **`CommentText`** (plain text through `linkify`, https only).
- **`VirtualList`:** `items`, `getKey`, `render`, `estimate`, `gap`; windowed past 50 rows,
  following the page scroll.
- **`MyProjectRow`** and **`ClientProjectPulse`** (`features/projects/ProjectPulse.tsx`).

Built in Phase 10 (money; amounts always integer paisa through `formatMoney`, labels through
`features/payments/labels.ts`, flags from the server — never compute an amount or a permission):
- **`EscrowTimeline`:** `stage` (Not funded → Funded → In review → Paid; Frozen or Refunded end
  the path); the current step is `aria-current="step"`.
- **`RatingStars`:** a native radio group (arrow keys), `value`, `onChange`, `legend`, `error`;
  `readOnly` renders stars with a text alternative.
- **`Countdown`:** `deadline` + the response's `server_time` (monotonic clock, refetch with
  `onExpire`), `prefix`; marked `data-volatile` for screenshots.
- **`PayoutBreakdown`:** `PayoutForClient[]` or `PayoutForMember[]`; one "why" sentence per row
  and a "Policy details" disclosure for the paper's numbers.
- **`SplitEditor`:** percentages to two decimals as basis points, a live total that must be
  exactly 100 %, "Use the suggestion".
- **`WalletCard`** / **`DepositDialog`** (`features/payments/WalletCard.tsx`; `prefill` opens it
  at a shortfall), **`AwaitingApprovalCard`**, and in `features/payments/MilestoneActions.tsx`
  `FundButton`, `SubmitButton`, `ReviewPanel`, `Rounds`; `SplitPanel`.
- Money hooks are in `features/payments/api.ts`; writes that move money take a key from
  `useIntentKey()` (the same key across retries of one intent, a new one after success).

Built in Phase 11 (reviews; vocabulary from `features/reviews/labels.ts`, mirroring
`app/core/review_labels.py`; flags from the server):
- **`ReviewDialog`** (`features/reviews/ReviewDialog.tsx`): one `RatingStars` group per
  category plus "Overall", an optional comment with a counter, "Check review" then a check step
  that says a review can't be changed before "Submit review". `buildReview` makes the typed body.
- **`ContestDialog`:** the reviewee's reason (20–2000) with the deadline stood in; "Contest review"
  → "Contest sent".
- **`ReviewsTab`** pieces: the blind status card ("N of M reviews submitted", window close stood
  in), pending rows, review cards (`article` named "X about Y") with neutral weight reasons.
- **`PostMortemTab`:** the schedule chart (planned vs actual SVG bars, "View as table"), delays
  ("+2 days because … finished late"), reputation changes, budget (client) or "Your payments".
- **`ClientAnalyticsPage`:** stat cards and a ratings chart with "View as table".

Built in Phase 13 (vocabulary from `features/challenges/labels.ts` and
`features/workspace/githubLabels.ts`, mirroring `app/core/coding_labels.py`):
- **`CodeEditor`** (`components/code-editor/`; CodeMirror 6, lazy, one chunk per language): `initial`,
  `languageId`, `label`, `onChange`, `handle` (`replace`), `extensions`. Pass `restrict.ts`'s
  extensions only in scored sessions. Its styles carry the page's CSP nonce.
- **`Workbench`** (`features/challenges/`): `TaskPane`, the editor, `Console` in a `SplitPane`. Both
  the practice page and the scored session use it; give it `run`, never fetch inside it.
- **`Pre`** (`TaskPane.tsx`): labelled program text. Program output is always a text node.
- **`GithubCard`** (`features/workspace/`): link, sync state, member counts, unmatched logins.

Built in Phase 14 (vocabulary from `features/disputes/labels.ts`, `features/sanctions/labels.ts`,
`features/reports/labels.ts` and `features/clients/labels.ts`, mirroring the backend's labels):
- **`PolicyDocument`** (`features/policies/`): renders a policy's structured sections (`p`, `note`,
  `ul`, `ol`, `table`) with a contents list. User text stays text.
- **`StageLine`** (`features/disputes/`): a case's five stages, the current one, its target date
  and who acts next. Use it on every case view; it is the one memorable element.
- **`CriteriaPicker`** (`features/payments/`): acceptance criteria to tick when requesting changes,
  each with what is missing.
- **`TrustBlock`** (`features/clients/`): a client's stars or "New client", payment record and
  would-work-again (from 3 answers).
- **`ReportButton`** (`features/reports/`): `targetType`, `targetId`, `compact` (icon-sized, for
  lists of comments and posts), `defaultCategory`; opens the report dialog.
- **The legal boundary:** the `LEGAL_BOUNDARY` constant in `features/disputes/labels.ts`, word for
  word; never rephrase it.

## 3. Shell and navigation

- `AppShell nav={…}`: top bar (logo → role home, Ctrl/⌘K palette, bell, account menu),
  sidebar (collapsible, remembered per user), bottom tab bar + More sheet on phones,
  page transition, skip link.
- Navigation config: `app/navigation.ts` (client, developer); admin in
  `features/admin/nav.ts` (admin chunk only). Pages not built yet have `phase` and show
  `ComingSoonPage` — add the real route in the phase that builds it and drop `phase`.
- Titles: route `handle: { title }`.

## 4. Screens (spec §13.5)

Public: homepage, login, admin TOTP, register, verify, forgot/reset, public projects
`/projects` + `/p/:id`, public developer `/d/:id`, 403/404/500/maintenance.
Developer: dashboard `/dev`, find `/dev/find`, project details + bid sheet, my bids + why not
selected, my projects, skill challenges + timed test + coding challenge, profile & portfolio,
reputation, earnings, notifications, settings.
Client: dashboard `/client`, create-project wizard, plan, bids, team formation, team, payments,
disputes, analytics.
Workspace `/w/:projectId/…`: overview, tasks (Kanban), timeline, milestones, team, check-ins,
files, discussion, payments, evidence, risks, reviews, post-mortem, disputes. Built through
Phase 9: everything up to risks except payments (Phase 10); `WorkspaceLayout`'s `BUILT` set
decides which tabs link.
Admin: dashboard, users, projects, formation runs, integrity flags, alerts, disputes,
reputation, payments, fairness analytics, content, settings, audit log.

## 5. Demo wireframes

See spec §13.9 for the landing page, client dashboard, create-project milestones step, CPM
plan, bids table, team formation (Demo 2 centrepiece), workspace overview, Kanban, milestone
review and reputation page. Follow those structures; adjust spacing with tokens.
