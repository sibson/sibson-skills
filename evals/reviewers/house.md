## House review checks

Ask each question of the diff. Report findings as `file:line — problem`, with no fix proposed.

- Can a first-time reader follow each sentence, message and doc passage on one pass? Vague, wordy, awkward or jargon-heavy text loses them, as does opening with the advanced case. Example: an explanation introduced an unfamiliar phrase where a general description would have been understood.
- Is anything hand-rolled, recomputed or routed the long way round? A library, framework or existing mechanism may already do it more simply. Example: custom discovery logic was written for something the platform likely exposes already.
- Does each name, condition and layout say what it means and match its neighbours? Readers infer behaviour from them. Example: two attributes playing parallel roles were named in unrelated styles.
- Are failure, ordering and alternate-mode paths handled, and does the logic live in the layer that owns it? Patching from outside leaves gaps. Example: a pending operation was never told that the thing it waited on had failed.
- Does each passage belong in this file, for this audience, and only once? Misplaced or repeated material buries what matters. Example: an introductory page carried fine detail better suited to reference documentation.
- Is every changed line needed for the stated purpose? Leftovers, pointless guards, stray reformatting and unrequested changes pollute the diff. Example: a check remained for a case that no caller could produce.
- Does each new function, helper or wrapper earn its place? Indirection costs the reader when a direct call or an existing object would serve. Example: a tiny standalone function only forwarded to a single library call.
- Has every claim about behaviour, defaults or necessity been confirmed against the code? Plausible statements are often wrong or stale. Example: documentation promised a starting state that the program never actually sets.
