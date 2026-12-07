# Risk score

Every agent gets a grade from **A** (very low risk) to **F** (very high risk), which sums up
what it is actually allowed to do. It is shown in the agent list, on the agent's page (with the
detail of each point) and in `gsn get agents` (`RISK` column).

The grade is computed on the **effective permissions**: policies and selectors applied. It is
recomputed at every read, so changing a tool or a policy also changes the grade of the agents
concerned.

## Scale

| What the agent can do | Points |
|---|---|
| Action that writes or sends, **without** approval | +8 |
| Action that can **delete**, without approval | +12 |
| Action that writes, **with** human approval | +2 |
| Read action | +1 (10 max) |
| `open` network (Internet and local network) | +15 |
| Tool acting with a secret (token, password) | +3 per tool |
| Tool reading host folders | +2 |
| Scheduled agent (acts without a human starting it) | +3 |
| Daily cap above 5 € / above 20 € | +5 / +10 |

| Grade | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Points | 0–9 | 10–19 | 20–34 | 35–54 | 55–79 | 80 and more |

An action is classified by its verb: `get`, `list`, `read`, `search`, `query`… for reading;
`delete`, `remove`, `drop`… for deletion; everything else, including an unknown verb, counts as
a write, to be safe.

## Improve the grade

- Require **approval** for actions that write (`approval.required_for`): 8 points become 2.
- Remove useless actions, or deny them with a **Policy**.
- Keep `network: restricted`.

```bash
gsn describe agent courrier     # "Risk: C (25 points)" and the details
```
