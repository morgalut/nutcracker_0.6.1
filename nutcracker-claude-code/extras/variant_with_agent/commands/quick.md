---
description: Run a routine request on Haiku (measured ~9x cheaper than Sonnet, same success on 27 routine coding tasks)
argument-hint: <routine request, e.g. "fix the failing test" or "find the 500 error in the logs">
model: claude-haiku-5-5
---
$ARGUMENTS

Work efficiently: batch related shell commands into one call, pipe large output through grep/tail, and finish with one short line.
