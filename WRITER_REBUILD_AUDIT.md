# StoryBuilder Writer Rebuild Audit

**Date:** 2026-12-29  
**Repository:** `tony21675/StoryBuilder`  
**Branch:** `main`  
**Target UI:** PySide6 Writer (`writer_qt.py`, launched by `start_writer_qt.sh`)  
**Separate application:** Story Bible remains a separate app.

This is an audit record, not a request to rewrite or migrate the novel. The purpose is to keep proven functionality and remove behaviors that contribute to voice drift, unwanted tone, or loss of author control.

No application source code or novel manuscript/canon data has been changed as part of this initial audit.

## 1. Preserve

These parts are useful and should remain unless later testing proves otherwise:

- Scene-by-scene drafting, with the author in control of scene intent.
- The current Author's Direction as the sole source of required events.
- Selected Scene Cast boundaries shared by Planner and Writer.
- Character cards, fixed canon, relevant locations, and previous-scene continuity.
- Accepted-scene continuity handoffs and explicit story-state updates.
- Optional scene planning that returns a short direction, not finished prose.
- ODT/TXT manuscript support and chapter/novel assembly.
- Confirmation before replacing accepted scenes.
- Safe, explicit novel-to-GitHub synchronization.
- Prompt traces saved locally, with manual upload only.
- The separate Story Bible and Writer applications.

## 2. Confirmed problems to remove or redesign

### A. No standing Writer system instructions

`builder/writer_helpers.py` loads the model with an empty system prompt. The Writer has no stable, always-on core contract. Most guidance is appended to the user prompt and varies by workflow.

**Decision:** Replace this with a layered instruction system: a small standing Writer contract, the novel's Writing Guide, scene-specific direction, and relevant canon/continuity. Apply the same rules to local and remote models.

### B. Hidden model conversation can carry across scenes

The local Writer engine is conversational. In the current Qt app, a new session is a manual action; switching novels or scenes does not itself clear the local model conversation. Normal Write and Continue calls do not consistently reset it. Rewrite clears context, and Prepare Scene clears context after planning, but that does not cover every path.

**Decision:** Remove hidden conversational carryover as a source of story context. Each generation should start clean and receive only explicit context assembled for that task. Continue should use the visible manuscript passage as its context.

### C. Minimal mode bypasses novel guidance

The `Test Minimal Prompt` path intentionally skips the novel's Creative Direction and `writing_preferences`.

**Decision:** Remove this from the ordinary writing workflow or move it into diagnostics. A user-facing writing mode must not silently drop the novel's core writing instructions.

### D. Passage revision does not use the same writing guidance

The selected-passage revision path receives Creative Direction and selected locations, but omits the novel's `writing_preferences`.

**Decision:** Use one shared prompt/context builder for Write, Continue, Rewrite, and AI passage revision so revisions cannot drift into a different voice.

### E. Broad mood labels can be mistaken for scene tone

*Taken at Dusk* currently stores the broad mood labels `Tense`, `Gritty`, and `Emotional`. The Writer receives these as general mood guidance. The novel also defines a dynamic mood progression, but the Creative Direction normalizer does not retain its custom `mood_progression` field. The more detailed progression is repeated in `writing_preferences`, which some current paths omit.

**Decision:** Keep broad genre/mood information as novel metadata, not as a command to make every scene tense or gritty. Use the approved progression and the tone chosen for the current scene.

### F. Draft check is not a prose-quality review

`builder/prose_health.py` checks mechanical issues such as duplicate passages, repeated phrases, unfinished text, and assistant commentary. It does not assess voice, over-description, florid phrasing, POV drift, or whether emotion is being overexplained.

**Decision:** Keep the mechanical checks, but do not present them as a complete prose review. Add a separate, targeted style/quality review.

### G. Draft replacement has no full version history

The current revision preview is useful, but ordinary generation can replace the visible draft and does not provide a persistent version timeline with word-level differences.

**Decision:** Add non-destructive versions and diffs for generated or revised text. No accepted manuscript text should be silently overwritten.

### H. No dedicated Writing Guide or approved voice samples

The Story Bible's `writing_preferences` field mixes audience/content permissions, broad story direction, opening-chapter instructions, pacing preferences, and POV rules. It is not a focused prose-voice specification, and the project has no dedicated author-approved voice sample.

**Decision:** Add a separate, editable Writing Guide. Keep story facts and plot direction in the Story Bible/plan. Build voice samples from prose the author explicitly approves; do not use discarded or assistant-generated prose as an unquestioned style model.

## 3. Audit of Taken at Dusk writing preferences

The current saved preferences are mostly useful. Do not discard them wholesale.

**Keep:**
- Adult readership and the distinction between permission for explicit content and a requirement to include it.
- Strong language and violence only when the story naturally calls for them.
- The unhurried, character-led early chapter and ordinary school-day opening.
- Natural introductions of the seven central characters over time.
- No forced ominous hints in the opening.
- Freedom to invent ordinary connective details while keeping established facts anchored.
- Natural pacing, trust in the reader, and no rigid scene checklist.
- Third-person past tense, close third-person, and one viewpoint character per scene.

**Re-scope rather than delete:**
- The warm opening, increasingly tense search, intense rescue, and darker later stretch are a story-specific mood progression. Keep this direction, but make its application scene-aware.
- Action/Crime/Thriller/Suspense/Drama remain useful genre labels. They must not become a demand for action, suspense, or heightened drama in every scene.

**Finding:** The current preferences do not instruct the Writer to use flowery prose. The stronger confirmed causes of drift are the missing standing Writer contract, inconsistent delivery of novel preferences, broad mood labels, and retained local model conversation history.

## 4. Brasslamp ideas to adapt

Use Brasslamp as a source of patterns, not as a package to clone:

- A distinct Writing Guide with voice/register rules and author-approved examples.
- Scene-by-scene co-authoring, with author edits becoming the continuity source for later scenes.
- A quality gate that detects concrete problems and provides targeted feedback, rather than making vague literary judgments.
- Pattern/repetition checks across scenes and chapters, with configurable warnings rather than indiscriminate bans.
- A living continuity record built from accepted pages.
- A review queue, word-level diffs, and reversible versions for all proposed changes.

Do not copy its entire architecture. Defer a full offscreen-world simulation and unattended whole-book autopilot until the basic drafting workflow is dependable. No automatic rewrite or acceptance of manuscript changes.

References:
- https://brasslamp.app/
- https://brasslamp.app/how-it-works
- https://github.com/brasslamp-app/brasslamp

## 5. Documentation discrepancy

The older section of `WRITER_APP_HANDOFF.md` says the Planner receives the novel's `writing_preferences`, while the later November 25 note and the current `build_scene_preparation_prompt()` intentionally omit them. Reconcile the handoff after the Planner/Writer instruction design is settled.

## 6. Audit status

This is the initial audit baseline. The next implementation work should address the instruction architecture and context isolation before adding more UI features. Preserve the known-good Writer and existing story packages until the rebuilt PySide6 workflow passes automated tests and live desktop verification.


## 7. First repair implemented

On December 29, 2026, the first focused repair was committed on `main`:

- Added separate standing system contracts for the Planner and Writer.
- Added shared assembly of the novel's Creative Direction and full writing preferences.
- PySide6 tasks now clear the local model conversation before independent tasks; changing model roles restarts the selected model with the correct role prompt.
- Minimal context now retains novel writing preferences and Creative Direction.
- AI passage revisions now receive the same novel writing guidance as scene writing.
- Preserved legacy Tkinter helper behavior by making the new system prompt parameter optional.

New tests cover system-prompt behavior, Planner/Writer separation, Minimal-path guidance, and local session isolation. Test execution and live desktop validation are still required before this repair can be called complete.


## 7. First repair implemented

On December 29, 2026, the first focused repair was committed on `main`:

- Added separate standing system contracts for the Planner and Writer.
- Added shared assembly of the novel's Creative Direction and full writing preferences.
- PySide6 tasks now clear the local model conversation before independent tasks; changing model roles restarts the selected model with the correct role prompt.
- Minimal context now retains novel writing preferences and Creative Direction.
- AI passage revisions now receive the same novel writing guidance as scene writing.
- Prompt traces now capture and classify the actual role-specific system prompt.
- Preserved legacy Tkinter helper behavior by making the new system prompt parameter optional.

New tests cover system-prompt behavior, Planner/Writer separation, Minimal-path guidance, local session isolation, and prompt trace accuracy. Test execution and live desktop validation are still required before this repair can be called complete.


## 8. Verification result

GitHub Actions **StoryBuilder checks #918** passed on December 29, 2026. It compiled the application and builder modules and ran **820 unit tests**, including the newly added Writer instruction, context isolation, and prompt-trace tests. Result: `OK`.

Live desktop generation with the installed local models remains outstanding. Do not treat CI success as desktop validation.
