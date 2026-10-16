# Pass 7 - radio-status integration

User-facing source-resolution progression:

1. `Probing beyond the veil...`
2. `Tracing essence resonance...`
3. `Host signature confirmed.`

Resolver profile names remain backend-only. The capability gate runs after resolution and before quality/location setup. It uses the canonical radio-indicator extender with Continue/Cancel for conditional attempts and a dismissible radio notice for terminal requested-type absence.

Capability messages:

- `Audio signature unconfirmed. Continue?`
- `Video signature unconfirmed. Continue?`
- `Audio and video signatures unconfirmed. Continue?`
- `Audio signature absent. Continue?` when Video is confirmed but silent
- `Audio signature absent.` when Audio was requested and confirmed absent
- `Video signature absent.` when Video was requested and confirmed absent
- `Audio and video signatures absent.` when both are positively absent

No capability popup is used. Final ffprobe output verification remains mandatory and unchanged. Native PySide/Windows runtime validation is still required for the actual extender animation and interaction.
