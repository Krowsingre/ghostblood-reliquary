# Pass 12 - Handler authority recovery and source-state polish

Pass 12 corrects the remaining regression introduced by requiring Ghostblood to pre-enumerate gallery-dl media before execution. A direct/intermediary URL remains preferred when gallery-dl exposes one. When `--resolve-json` cannot provide a usable direct record, Ghostblood uses gallery-dl `--simulate` as the non-downloading acceptance check. A successful simulation produces one handler-backed source descriptor targeting the original URL.

Handler-backed execution remains isolated inside the existing private staging workflow. Video execution no longer reports an arbitrarily newest gallery file as final; shared staging reconciliation must identify exactly one plausible media file. Audio execution similarly refuses multiple downloaded media files instead of selecting the largest. Final ffprobe stream verification and the requested-output contract remain mandatory before publication.

Source-resolution UI now keeps the real entered URL visible while `Probing beyond the veil...`, capability confirmation, and `Target not found.` are shown. The blank transfer progress track appears only once the workflow has moved into download/transfer progress. `Target not found.` continues to lock the function bar until Cancel, and that Cancel action uses the same cancel-state styling as the probing Cancel button.

Native Windows visual validation and a real Audiochan acceptance download are still required before claiming runtime verification of those behaviors.
