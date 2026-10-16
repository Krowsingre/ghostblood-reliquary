# Pass 14 - Function-bar quality morph and URL attempt history

## Quality step

The Home function-bar shell remains fixed and centered. During quality selection the normal URL line edit is hidden and the quality combo occupies the exact same card-local geometry: `14,12,488,38`. The canonical selected radio node and `ProgressStatusBubble` render `Choose download quality` in the lower row. Confirm and Cancel remain on the right. Audio/Video and the normal Home action are hidden for the entire quality state.

The quality container remains a child of `download_card`, so `download_card` must not set `WA_TransparentForMouseEvents` during that state. Only the external folder-picker transition may block the card as a unit.

Because the quality prompt is radio-derived, `_download_step_mode` and `_download_step_transitioning` participate in `_radio_extender_active()`, preserving the same mirrored auxiliary-gap centering rule used by the other radio-message states.

## URL attempt history

Two `UrlHistoryChevronButton` controls form a vertical unit with the existing plus control. Up is the lower half of an X and sits above plus; Down is the upper half of an X and sits the same distance below. All three use the same 20-pixel logical control size and visual treatment.

The history is session-local and stores attempted URLs only when the normal Home Download/Record action is invoked. Direct text edits and the plus control do not add entries. From the present state, Up loads the newest attempted URL; repeated Up moves backward. Down moves forward and clears the path field when it reaches the present state.

## Validation

Source-level regression suite: 213 tests discovered, 210 passed, 3 skipped because PySide6 is unavailable in this environment. Native Windows visual/interaction validation is still required for the exact morph animation, dropdown interaction, and glyph alignment.
