# Checkpoints and resume

The runtime saves the run's state (conversation with the model, counters, elapsed time):

```yaml
  checkpoint:
    every: tool_call     # tool_call (default) | step | manual
    retain: 10           # checkpoints kept per run
    maxResumes: 3        # automatic resumes
```

If the container disappears (outage, crash, pause, upgrade), the run is requeued and resumes
from its last checkpoint: tool calls already made are not replayed, and the limits (tokens,
timeout) apply to the whole run.

```bash
gsn checkpoints 56                     # a run's checkpoints
gsn resume watch --from 2              # restart from checkpoint 2
gsn resume watch --from 2 --run 56     # a given run, even one that failed
```

!!! note
    A tool call in progress at the moment of the outage may be replayed. For an action that
    writes, require an [approval](approbations.md): it is executed only once.
