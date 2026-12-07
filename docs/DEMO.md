# Demo script

Target length: about a minute, once the server is connected. That duration has not been measured.

Demo mode. No API keys. Nothing is sent to Jira, Google, or Slack. The week is Monday through Sunday. The sample dates move with today, so the counts below stay the same next month. The week-ending date is whatever Sunday that week is. "Due today" follows `STATUS_TIMEZONE`, which defaults to UTC.

Say these prompts in order. Wait until each answer is on screen before you say the next one.

## 1. Which projects

> List the projects you can report on.

You should see two projects:

- Northwind Portal, key `PORTAL`
- Harbor Billing, key `BILL`

## 2. Where PORTAL stands

> Where is Northwind Portal this week?

You should see this shape. The week-ending date is the Sunday of the current week.

- To do: 3. In progress: 1. Blocked: 2. Done this week: 1. Open: 6.
- Blockers: `PORTAL-16` is waiting on legal. `PORTAL-21`, "Homepage banner is stuck", is blocked and has no reason.
- Done this week includes `PORTAL-12`, "Pick the typeface".
- `PORTAL-19`, "Renew the TLS certificate", is due today.
- The to-do count includes a ticket whose title is blank. That ticket is not listed on its own. It is only part of the count of 3.
- `PORTAL-7` is an older done item. It does not appear.

## 3. Preview, and stop

> Preview this week's status for PORTAL. Note: Legal is the holdup. Do not post it yet.

You should see the plan, including this chat text, and an approval token. The sheet and the channel are `demo-sheet` and `demo-channel`. Nothing has been written yet.

```text
Status for Northwind Portal (PORTAL)
Week ending <this Sunday>
To do: 3 | In progress: 1 | Blocked: 2 | Done this week: 1 | Open: 6
Blockers: PORTAL-16: Waiting on legal; PORTAL-21: Homepage banner is stuck
Note: Legal is the holdup.
```

Read it. If the note or the counts are wrong, do not approve. Ask for a new preview.

## 4. Approve

> I approve that preview. Confirm it.

You should see outcome `completed`. The log result is `appended row 1 on sheet demo-sheet`. The chat result is `posted message 1 to demo-channel`. The message is the text from the plan, not a new draft.

## 5. Confirm again

> Confirm the same token again.

You should see the same result. There is no second row and no second message.
